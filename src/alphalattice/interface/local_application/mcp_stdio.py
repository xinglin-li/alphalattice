"""Model-oriented workspace tools through the registered Host operations."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import Future
from contextlib import AbstractContextManager, contextmanager, nullcontext, suppress
from contextvars import copy_context
from functools import partial
from importlib import import_module
from io import StringIO
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from time import monotonic
from typing import Any, Final, NamedTuple, Protocol, TextIO, cast
from uuid import UUID, uuid4

from anyio import (
    CancelScope,
    create_memory_object_stream,
    create_task_group,
    wrap_file,
)
from mcp import MCPError, types
from mcp.server import Server, ServerRequestContext
from mcp.server.stdio import stdio_server
from pydantic import AnyUrl, ValidationError

from alphalattice.capabilities.domain_contracts.environment import package_versions
from alphalattice.capabilities.domain_contracts.project_layout import (
    RECORD_UNREADABLE,
    RESEARCH_WORKSPACE_MANIFEST_NAME,
    DataRootInvalid,
    WorkspaceDataRootRefusal,
    held_serve_data_root,
    keep_question_home,
    keep_release_files,
    project_asked_in,
    question_homes,
    read_research_workspace_document,
    recorded_data_root,
    recorded_research_workspace,
    resolve_workspace_data_root,
    restored_and_unopened,
    workspace_in_project,
)
from alphalattice.kernel.config import TERMINAL_SETUP_APP, data_root, mcp_client_app
from alphalattice.kernel.config import current as process_config
from alphalattice.kernel.execution import ThreadWork, execution_port
from alphalattice.kernel.files import path_spelling, resolved_path
from alphalattice.kernel.storage import host_lease_held

from . import answer_heads, call_span, cli_invocation, tool_forms, tool_lines
from .cli import _workspace, needs, workspace_data_root_refusal
from .cli_contract import (
    CONTROL_OPERATIONS,
    MCP_APP,
    MCP_TOOL,
    READ_OPERATIONS,
    WAIT_EXITS,
    agent_provenance_headers,
    client_failure,
    client_refusal,
    command,
    command_table,
    entry,
    join,
    operation_schema,
    outcome_of,
    reconcile_sql,
    refusal_code,
    refusal_words,
    schema_families,
    shell,
    terminal_serve_command,
    tool_name,
    worded,
    worded_refusal,
)
from .cli_invocation import command_prefix
from .cli_profile import RETIRED_BUNDLE_ROLES, RETIRED_COMMANDS, SENTENCE_CHARACTERS
from .client import (
    COMPACT_UUID_REFERENCE,
    PAGE_REFUSED,
    LocalResearchClient,
    _bundle_directory,
    attached,
    compact_display,
    delivered_messages,
    delivery_record,
    member_cursor,
    own_wait,
    pages_apart,
    report_page,
    saved_answer_bytes,
    saved_answer_json,
    whole_references,
)
from .command_cards import commands_beside, refused_form
from .failure_codes import (
    DOCUMENT_REFUSALS,
    LocalResearchClientError,
    client_recovery_fields,
    host_contact_error,
    unforeseen_refusal,
)
from .host_lookup import (
    LATE_HOST_PROBE_SECONDS,
    OWN_WORKSPACE,
    asked_workspace,
    holds_its_manifest,
    moved_from,
    one_start,
    question_workspace,
    serving_answer,
    standing_workspaces,
    workspace_absence_recovery,
    workspaces_here,
)
from .lead_steps import NOT_COVERED, STEP_SCHEMA, STEPS, take
from .native_usage import native_profile
from .portfolio_research import request_document_schema
from .stands_here import STANDS, absent_kinds
from .thin_cli import (
    DEFAULT_HTTP_WAIT_SECONDS,
    FIRST_USE_NOTICE,
    HOST_STARTER,
    WORKSPACE_OPTION,
    HostStartOutcome,
    HostStartRefusal,
    agent_session_values,
    caller_settings,
    confirm_host_activity,
    connect_current_host,
    host_contact_lifetime,
    leaves_hosts,
    one_command,
    serve_held,
    workspace_connection_key,
)
from .what_follows import laid_out


def _schema(
    fields: tuple[str, ...],
    *,
    required: frozenset[str] = frozenset(),
    operation: str | None = None,
) -> dict[str, Any]:
    field_set = frozenset(fields)
    # Every field the tool takes is typed without null: an argument left out is not sent. The
    # operation's selector groups come with it; the tool names the operation, never its caller.
    registered = operation_schema(
        request_document_schema(field_set), list(fields), operation=operation, required=field_set
    )
    properties = registered["properties"]
    properties.pop("operation", None)
    for field, spec in properties.items():
        if spec.get("format") == "uuid":
            properties[field] = {
                "anyOf": [
                    spec,
                    {
                        "type": "string",
                        "pattern": f"^{COMPACT_UUID_REFERENCE}$",
                        "maxLength": 12,
                    },
                ],
            }
    if "limit" in properties:
        properties["limit"]["maximum"] = min(20, properties["limit"]["maximum"])
    return {
        **registered,
        "type": "object",
        "required": sorted(required),
        "additionalProperties": False,
    }


_WAIT_SCHEMA = _schema(("task_id",), required=frozenset({"task_id"}))
_WAIT_SCHEMA["properties"]["deadline_seconds"] = {
    "type": "number",
    "exclusiveMinimum": 0,
    "maximum": tool_lines.WAIT_SECONDS,
    "description": "Seconds your call may take. The wait returns before it.",
}
_WAIT_SCHEMA["required"].append("deadline_seconds")
_STEP_WAIT_SCHEMA = {
    **_WAIT_SCHEMA,
    "properties": {**_WAIT_SCHEMA["properties"], "step": STEP_SCHEMA},
    "required": ["deadline_seconds"],
}
_WAITING_LIFECYCLES = frozenset({"QUEUED", "RUNNING", "DEFERRED", "CANCEL_REQUESTED"})
_SERVE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "workspace": {
            "type": "string",
            "minLength": 1,
            "maxLength": 4096,
            "description": "The research workspace folder, inside the folder the agent opened. It "
            "is absolute, or relative to it. A new folder is initialized without preparing data; "
            "this server chooses its data root as the CLI does. Omit it once the project's first "
            "use has completed: this server serves the research workspace it recorded then.",
        },
        "port": {
            "type": "integer",
            "minimum": 0,
            "maximum": 65535,
            "description": "As an answer's call names it.",
        },
        "resident": {"type": "boolean", "description": "As an answer's call names it."},
        "no_resident": {
            "type": "boolean",
            "description": "As an answer's call names it. Never with resident.",
        },
    },
    "additionalProperties": False,
}
_SEARCH_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "sentence": {
            "type": "string",
            "minLength": 1,
            "maxLength": SENTENCE_CHARACTERS,
            "description": "The wish, the question or the refusal, in English or Chinese.",
        }
    },
    "required": ["sentence"],
    "additionalProperties": False,
}
_ISSUE_CHOICE = (
    "data_issue_case_token",
    "data_issue_evidence_hash",
    "data_issue_option_id",
    "data_issue_option_hash",
)
_ISSUE_SCHEMA = _schema((*_ISSUE_CHOICE, "task_id", "data_issue_grant_hash"))
_ISSUE_SCHEMA["required"] = list(_ISSUE_CHOICE)
_ISSUE_SCHEMA["oneOf"] = [{"required": ["task_id"]}, {"required": ["data_issue_grant_hash"]}]
_ISSUE_SCHEMA["properties"]["task_id"]["description"] = (
    "The blocked preparation Task to request approval for. Supply either this ID or the grant."
)
_ISSUE_SCHEMA["properties"]["data_issue_grant_hash"]["description"] = (
    "The person's grant for this choice, which carries its own Task scope."
)
_CALL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "command": {
            "type": "string",
            "minLength": 1,
            "maxLength": 128,
            "description": "Its words, as `study show`.",
        },
        "fields": {
            "type": "object",
            "description": "By name, as `search_docs` of its words gives them.",
        },
        "deadline_seconds": {
            **_WAIT_SCHEMA["properties"]["deadline_seconds"],
            "description": "Seconds, for a command that waits.",
        },
    },
    "required": ["command"],
    "additionalProperties": False,
}
for _tool_schema in (_WAIT_SCHEMA, _STEP_WAIT_SCHEMA, _ISSUE_SCHEMA, _CALL_SCHEMA):
    _tool_schema["properties"]["workspace"] = {
        "type": "string",
        "minLength": 1,
        "maxLength": 4096,
        "description": "As an answer's call names it.",
    }
_RUN_SCHEMA: dict[str, Any] = {
    **_CALL_SCHEMA,
    "properties": {
        **_CALL_SCHEMA["properties"],
        "document": {
            "type": "object",
            "properties": {"operation": {"enum": command_table()["internal"]}},
            "required": ["operation"],
            "description": "An exact document offered for an operation with no standalone command.",
        },
    },
    "required": [],
    "oneOf": [
        {"required": ["command"], "not": {"required": ["document"]}},
        {
            "required": ["document"],
            "not": {
                "anyOf": [
                    {"required": [name]} for name in ("command", "fields", "deadline_seconds")
                ]
            },
        },
    ],
}
_COMPOSED_RETRIES = frozenset({"wait_task", "resolve_data_issue"})
_SUMMARY_BYTES = 8 * 1024
_SUMMARY: Final = "alphalattice.mcp-result-summary.v1"
_FORM_REFUSALS: Final = DOCUMENT_REFUSALS | {"local_client.usage_invalid"}
"""The refusals of how a call is written, each answered with its command's card."""
_RESOURCE_BYTES: Final = 160
"""What the address of a saved answer's resource takes of a head's print."""
_SUMMARY_FIELDS: Final = (
    "status",
    "failure_code",
    "refused",
    "next_action",
    "workspace",
    "workspace_id",
    "caller",
    "task_id",
    "goal_id",
    "lifecycle",
    "receipt_hash",
    "case_token",
    "report_page",
    "next_command",
    "next_requests",
    "next_templates",
    "next_left",
)
"""What a result too long to print whole keeps at its top, beside its `summary`."""
_SMALLEST: Final = ("status", "failure_code", "next_requests", "representation", "resource_uri")
"""What the smallest form of any answer keeps."""
_STEP_BYTES: Final = 1024
"""What the next steps of a bounded answer take."""
_NO_SENDER: Final = "A `step` goes from the session it was offered to, and this call names none."
_FAULTS_SHOWN: Final = 6
"""How many of a refused call's faults are told in words; its `fields` name each."""
_CALLS: Final[dict[str, str | dict[str, Any]]] = {
    "search_docs": {"sentence": "How much could I lose with these positions?"},
    "read": "analyze look",
    "run": "analyze foretell",
    "workbench_show": {},
    "wait_task": {"task_id": "01a2bfb2-020", "deadline_seconds": 60},
    "serve_workspace": {},
}
"""A call that passes, of each tool that is no command's own: its arguments, or the command whose
example it is."""
_LOGGER: Final = logging.getLogger(__name__)
_RESOURCE_SLOTS = 8
_RESOURCE_NOT_FOUND = -32002


def _journey() -> dict[str, tuple[str, str, dict[str, Any]]]:
    """Each listed operation, and each of the journey's, as a tool named by its command, with when
    to use it or its command's purpose, and the request's own fields, the required ones required."""
    table = command_table()
    named = {op: line for line, ops in table["commands"].items() for op in ops}
    tools: dict[str, tuple[str, str, dict[str, Any]]] = {}
    for operation in sorted({*table["journey"], *table["listed"]}):
        contract = table["fields"][operation]
        schema = _schema(
            tuple(contract["allowed"]),
            required=frozenset(contract["required"]),
            operation=operation,
        )
        words = table["listed"].get(operation) or table["purposes"][operation]
        tools[tool_name(named[operation])] = (operation, words, schema)
    return tools


TOOLS = {
    **_journey(),
    "search_docs": (
        "SEARCH_DOCS",
        "Use to ask about AlphaLattice: what it can do, install, update, privacy, a refusal. Also "
        "to backtest, screen stocks or test a price gap (spread, pairs). Give it a sentence or a "
        "command's words.",
        _SEARCH_SCHEMA,
    ),
    "read": (
        "READ",
        "Use to read by a command's words and fields: studies, factors, risk, filings, records. "
        "`answer show` reads a part an answer left out: `file` is its `resource_uri`, `section` "
        "the part's path.",
        _CALL_SCHEMA,
    ),
    "run": (
        "RUN_COMMAND",
        "Use to start, record, change or export: name the `command`, or send an answer's "
        "`document` alone. What only the person decides needs their words in "
        "`fields.person_confirmation`.",
        _RUN_SCHEMA,
    ),
    "workbench_show": (
        "WORKBENCH_SHOW",
        "What the person has open in the Workbench. Read it first when they say it, this or these "
        "two and name nothing.",
        {"type": "object", "properties": {}, "additionalProperties": False},
    ),
    "wait_task": (
        "STATUS",
        "Use to wait for a Task, or to take a next step an answer gives with a `step`.",
        _STEP_WAIT_SCHEMA,
    ),
    "resolve_data_issue": (
        "DATA_ISSUE_CONFIRM",
        "Apply an exact data-issue choice under a person's grant, or ask for that grant.",
        _ISSUE_SCHEMA,
    ),
    "serve_workspace": (
        "SERVE",
        "Use when an answer says no Host serves the workspace. It starts or reuses one.",
        _SERVE_SCHEMA,
    ),
}
"""Every name this server answers: the listed operations, the journey's, and the composed ones, by
which any command is read or run, the product is asked in a sentence, what the person has open is
told, a Task is waited on, a data-issue choice asks for the person's grant when it needs one, and
the Host starts from this server, outside its agent's sandbox (`serve_held`)."""
LISTED: Final = (
    "search_docs",
    "read",
    "run",
    "wait_task",
    "serve_workspace",
    *(name for name, (op, _, _) in TOOLS.items() if op in command_table()["listed"]),
)
"""The tools every app is shown, the same for each. Any other name of `TOOLS` is still answered: an
older session or a saved step calls it."""
QUESTIONS: Final = frozenset({"look", "compare", "relate", "foretell", "data_ask"})
"""The tools that answer about a name, with no list and no first use before them."""
_READS: Final = frozenset(
    {name for name, (operation, _, _) in TOOLS.items() if operation in READ_OPERATIONS}
    - QUESTIONS
    - {"wait_task"}
)
"""The other tools that read the workspace (`opened_by_a_read`). A wait has a deadline of its own,
which a start would pass."""
_AT_HAND: Final = QUESTIONS - {"data_ask"} | {"search_docs"}
"""The tools an app that shows only names until it searches keeps before its agent whole."""
INTRODUCTION: Final = (
    "Prices, returns, volatility and history of US-listed stocks and funds, the revenue and other "
    "figures of a company's SEC filings, and tests of a strategy on past data: AlphaLattice works "
    "them out here, from daily prices and those filings.\n"
    "Before you work on a problem you may look in the library of task graphs for one like it, "
    "take ideas from it, join two or go your own way; a plain question needs none. "
    '`search_docs` opens each by name, and "task graphs" says what each is for: '
    "answer-from-givens, find-a-fact, compare, make-a-rule, test-a-claim, test-a-rule, "
    "recall, keep-running.\n"
    "Your own Python file can call these commands as functions and get tables back: `from "
    "alphalattice import script`, run by `alphalattice script run FILE`.\n"
    "- look: one to five names, their returns, swings and falls.\n"
    "- compare: which did better, and whether by more than chance.\n"
    "- relate: how a name moves with the market, its sector or another name.\n"
    "- foretell: how far a name may move next, and how sure that is.\n"
    "- data_ask: any other figure held here, by one SELECT.\n"
    "- search_docs: asked in a sentence, what AlphaLattice can do, the command for a wish, "
    "the way out of a refusal.\n"
    '- "Show me a five-minute trial" asks for one thing made for it, no round of these tools: '
    'run({"command": "tryout run", "fields": {"objective": "THEIR WORDS"}}).\n'
    "- If a question seems to rest on something from before, there is a long-term memory: "
    "direction list has what the person said and settled, record list the work done here. When "
    "they settle, drop or put off a thing, direction keep leaves it there word for word, for the "
    "next talk here.\n"
    "A question about names needs no setup, no list and no question to the person: the names given "
    "are the yes to read their public prices and reports. The first answer in a folder opens a "
    "research workspace there.\n"
    f"Not built in, though a source of your own can bring them: {absent_kinds()[0]}. Not here at "
    f"all: {absent_kinds()[1]}."
)
"""What an app tells its agent of this server when a session starts, by the start (`release_boot`)
and by this server alike: an agent that is shown only the names of the tools has nothing else.
Codex shows its first line alone, cut at 250 characters, so that one says all by itself."""


type Line = Callable[[list[str]], int]
"""Runs one command line in this process, as the installed entry composes it."""


class _ArgumentsValidator(Protocol):
    def is_valid(self, instance: object, /) -> bool: ...

    def iter_errors(self, instance: object, /) -> Iterable[tool_forms.Broken]: ...


class _ValidatorFactory(Protocol):
    FORMAT_CHECKER: object

    def __call__(
        self, schema: dict[str, Any], *, format_checker: object = None
    ) -> _ArgumentsValidator: ...


_draft_validator = cast(_ValidatorFactory, import_module("jsonschema").Draft202012Validator)
_VALIDATORS = {
    name: _draft_validator(schema, format_checker=_draft_validator.FORMAT_CHECKER)
    for name, (_, _, schema) in TOOLS.items()
}


def _local_refusal(
    error: LocalResearchClientError,
    document: dict[str, Any],
    workspace: Path | None,
    tool: tuple[str, dict[str, Any]] | None = None,
    *,
    recorded_read: bool = False,
) -> dict[str, Any]:
    code = str(error)
    # A later session finds the workspace the project recorded and no Host: it ended with the
    # session that started it, or by itself. This server's own tool is the way on.
    ended = recorded_read and code == "local_client.service_not_running"
    if ended or code == _UNBOUND:
        opens = workspace if ended else question_workspace(Path.cwd().resolve())
        serve = {
            "server": "alphalattice",
            "name": "serve_workspace",
            "arguments": {} if opens is None else {"workspace": str(opens)},
        }
        return {
            "status": "REFUSED",
            "failure_code": code,
            "next_action": "SERVE_THE_WORKSPACE",
            "detail": worded("local_client.mcp_workspace_serve"),
            "next_requests": {"serve": {"mcp_tool": serve}},
        }
    timeout = error.transport_timeout
    refusal, facts = client_failure(
        code,
        error.transport_request or document,
        error.__cause__,
        DEFAULT_HTTP_WAIT_SECONDS if timeout is None else timeout,
        False,
        workspace,
    )
    detail = worded(refusal.detail)
    commands = error.next_commands
    if error.workspace_absence is not None:
        detail, intended = workspace_absence_recovery(error.workspace_absence, str(detail))
        if intended is not None:
            if tool is not None and tool[0] in _COMPOSED_RETRIES:
                name, arguments = tool
                facts["next_requests"] = {
                    "retry": {
                        "mcp_tool": {
                            "server": "alphalattice",
                            "name": name,
                            "arguments": {**arguments, "workspace": str(intended)},
                        }
                    }
                }
            elif retry := command(document, prefix=entry(intended, full=True)):
                commands = [retry]
    return {
        "status": "REFUSED",
        "failure_code": code,
        "detail": detail,
        "next_action": refusal.next_action,
        **client_recovery_fields(error),
        **({"next_commands": commands} if commands is not None else {}),
        **facts,
        **({"binding_context": error.binding_context} if error.binding_context else {}),
    }


def _wait_task(
    client: LocalResearchClient,
    document: dict[str, Any],
    deadline: float,
    progress: Callable[[int, int], None] | None,
) -> tuple[dict[str, Any], bytes]:
    began = monotonic()
    # Reserve a single allowance for the Host to project and send its last STATUS.
    wait_until = began + (deadline - began) * 0.75
    answer, raw = client.exchange(
        document, timeout=min(DEFAULT_HTTP_WAIT_SECONDS, deadline - began)
    )
    verified = answer.get("verified_stage_count", 0)
    lifecycle = answer.get("lifecycle")
    reported = False
    while lifecycle in _WAITING_LIFECYCLES and (now := monotonic()) < wait_until:
        answer, raw = client.exchange(
            {**document, "wait_seconds": min(20.0, wait_until - now)},
            timeout=min(DEFAULT_HTTP_WAIT_SECONDS, deadline - now),
        )
        current = answer.get("lifecycle")
        count = answer.get("verified_stage_count", 0)
        started = lifecycle == "QUEUED" and current == "RUNNING" and count == verified
        if progress is not None and (count > verified or (started and not reported)):
            progress(count, answer["total_stage_count"])
            reported = True
        verified = max(verified, count)
        lifecycle = current
    return answer, raw


def _waits_on(answer: dict[str, Any], workspace: Path, task: str) -> dict[str, Any]:
    """The answer of a wait its call ended before its Task did: which Task stands, in which
    workspace, and the wait that takes it up again, which starts nothing. A deferred Task goes on
    by the request its own answer offers, never by a wait."""
    stands = {"workspace": str(workspace), "wait_status": "MAX_WAIT_TASK_CONTINUES"}
    if answer["lifecycle"] in WAIT_EXITS:
        return {**answer, **stands}
    onward = join([*entry(workspace), "activity", "wait", "--task", task], shell())
    said = {key: value for key, value in answer.items() if value is not None}
    offered = {"wait": onward, **(answer.get("next_commands") or {})}
    return {**answer, **refusal_words("wait.timeout"), **said, **stands, "next_commands": offered}


def _issue_result(
    client: LocalResearchClient, document: dict[str, Any], task_id: str
) -> tuple[dict[str, Any], bytes | None]:
    answer, raw = client.exchange(document)
    if refusal_code(answer) != "feature_input.human_confirmation_required":
        return answer, raw
    preview, preview_raw = client.exchange({**document, "operation": "DATA_ISSUE_PREVIEW"})
    if refusal_code(preview):
        return preview, preview_raw
    approval = {**document, "operation": "DATA_ISSUE_DELEGATE", "task_id": task_id}
    whole_references(approval, client.workspace)
    issues = client.request(
        {"operation": "DATA_ISSUES", "data_issue_case_token": document["data_issue_case_token"]}
    )
    if approval not in (issues.get("next_requests") or {}).values():
        return answer, raw
    approval_command = command(approval, prefix=entry(client.workspace, full=True))
    if approval_command is None:
        return answer, raw
    return {
        **answer,
        "status": "PENDING_APPROVAL",
        "approval": {"kind": "PERSON_DATA_ISSUE_GRANT", "command": approval_command},
    }, None


_OUTPUTS: Final = {
    name: tool_forms.output_schema(op if op in command_table()["listed"] else None)
    for name in LISTED
    for op in (TOOLS[name][0],)
}
_GIVES: Final = {name: _draft_validator(schema) for name, schema in _OUTPUTS.items()}
"""What checks each listed tool's answer before it is sent."""


class _OwnerReply(NamedTuple):
    """The owner's projection, its original bytes and the authenticated workspace scope."""

    answer: dict[str, Any]
    raw: bytes | None = None
    workspace_key: str | None = None
    whole: bytes | None = None
    """A step's whole answer, beside the bounded one its command printed."""
    door: tool_lines.Door = tool_lines.Door()
    """Where its next steps go, as calls."""
    asked: Path | None = None
    """The workspace its call named, in which its saved answer is read again."""
    sent: Mapping[str, Any] | None = None
    """The request a committee member's own wait goes on from, once what it is shown is known."""
    went: Path | None = None
    """The workspace a change that names none went to, which its answer says."""


class _Served(NamedTuple):
    """The workspace this server's own `serve_workspace` started or reused, and the id its
    manifest first named it by."""

    workspace: Path
    id: str | None

    @classmethod
    def at(cls, workspace: Path) -> _Served:
        return cls(workspace, _id_of(workspace))

    @classmethod
    def kept(cls, served: _Served | None, workspace: Path) -> _Served:
        """What a question opened again: the folder already served keeps the id it was served by."""
        return served if served is not None and served.workspace == workspace else cls.at(workspace)


def _id_of(workspace: Path) -> str | None:
    """The id a folder's manifest names its workspace by; None where none is read."""
    with suppress(OSError, ValueError, KeyError, TypeError):
        return str(read_research_workspace_document(workspace)["workspace_id"])
    return None


def _change_workspace(
    named: Path | None,
    directory: Path | None = None,
    *,
    served: _Served | None = None,
    sender: tuple[str, str] | None = None,
    asks: bool = False,
) -> tuple[Path, bool] | dict[str, Any]:
    """Where a change goes: as the CLI resolves it, for the session that calls by its own `sender`
    where this server's settings name none. Where that session has no binding at all, the workspace
    this server served or the project's own, while the two can only mean one: a change
    is never sent to a workspace that may not be the one meant. A binding that could not be read,
    or is another project's, is refused as such. A change that is part of a question (`asks`) stays
    with it; any other is the project's first work, and goes to the project's own (`_to_work`)."""
    at = _change_goes_to(named, directory, served=served, sender=sender)
    return at if asks or isinstance(at, dict) else _to_work(*at)


_ASKING_OPERATIONS: Final = frozenset(
    operation
    for name in tool_lines.ASKING
    for operation in command_table()["commands"].get(name, ())
)


def _change_goes_to(
    named: Path | None,
    directory: Path | None,
    *,
    served: _Served | None,
    sender: tuple[str, str] | None,
) -> tuple[Path, bool] | dict[str, Any]:
    try:
        return _workspace(named, directory)[0], False
    except LocalResearchClientError as error:
        if str(error) != _UNBOUND:
            raise
        unbound = error
    if sender is not None:
        host, thread = sender
        settings = _session_settings(thread, host)
        call = cli_invocation.Call(Path.cwd(), settings, StringIO(), StringIO())
        scope = cli_invocation.CLI_CALL.set(call)
        try:
            return _workspace(named, directory)[0], False
        except LocalResearchClientError as error:
            if str(error) != _UNBOUND:
                raise
        finally:
            cli_invocation.CLI_CALL.reset(scope)
    recorded = _project_workspace()
    if isinstance(recorded, dict):
        return recorded
    if served is None:
        if recorded is None:
            raise unbound
        return _workspace(recorded, directory)[0], True
    now = _id_of(served.workspace)
    if served.id is not None and now != served.id:
        return _undecided(_REPLACED, served.workspace, recorded)
    if recorded is not None and (now is None or _id_of(recorded) != now):
        return _undecided(_TWO, served.workspace, recorded)
    return served.workspace, True


"""One change at a time begins the project's own workspace."""


def _to_work(workspace: Path, unnamed: bool) -> tuple[Path, bool] | dict[str, Any]:
    """Where a change goes that would go to a workspace of questions alone: the project's own,
    started for it, whose start takes over what was asked. Any other stays where it is."""
    if (project := project_asked_in(workspace)) is None:
        return workspace, unnamed
    with one_start(project):
        moved = moved_from(workspace)
        if moved is not None and (moved / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file():
            return moved, True
        leaves = resolved_path(workspace).is_relative_to(path_spelling(data_root()))
        at = OWN_WORKSPACE if moved is None else str(moved)
        target = serve_target({"workspace": at}, cwd=project, leaves=leaves)
        if isinstance(target, dict):
            return target
        answer = _launched(*target, leaves)
        return (target[0], True) if answer["status"] in _SERVING else answer


_TWO: Final = "local_client.workspace_one_of_two"
_REPLACED: Final = "local_client.workspace_replaced"


def _undecided(code: str, served: Path, recorded: Path | None) -> dict[str, Any]:
    """The refusal of a change that may mean either of two workspaces, with each folder's own line
    that binds this session to it."""
    folders = {"served": served} | ({} if recorded in (None, served) else {"recorded": recorded})
    detail = str(refusal_words(code)["detail"]).format(served=served, recorded=recorded or "-")
    binds = {
        name: join([*entry(folder), "session", "bind"], shell()) for name, folder in folders.items()
    }
    return _refusal(code, detail=detail, next_commands=binds)


def _read_workspace(
    named: Path | None, directory: Path | None = None, *, served: _Served | None = None
) -> tuple[Path, bool] | dict[str, Any]:
    """Resolve a read as the CLI does, or read the workspace this server served or the project's
    own, which a question asked there goes to as well."""
    try:
        return _workspace(named, directory)[0], False
    except LocalResearchClientError as error:
        if str(error).partition(":")[0] not in (_UNBOUND, _UNVERIFIED):
            raise
        if served is not None:
            return served.workspace, True
        recorded = _project_workspace()
        if recorded is None:
            raise
        if isinstance(recorded, dict):
            return recorded
        return _workspace(recorded, directory)[0], True


def _not_started(
    error: HostStartRefusal, document: dict[str, Any], workspace: Path | None
) -> dict[str, Any]:
    """Why no Host was started for a call, in the launch's own words, or in those of the Host that
    was found in its place."""
    if error.contact is None:
        return error.answer
    return _local_refusal(host_contact_error(error.contact), document, workspace)


def _own_workspace(named: Path | None) -> Path | None:
    """The workspace of the opened project or this connection itself, whatever path a call names
    or had served: a folder a call may choose is no place this server reads a document from."""
    with suppress(LocalResearchClientError):
        at = _read_workspace(named)
        return None if isinstance(at, dict) else at[0]
    return None


def _session_settings(thread: str | None, host: str) -> dict[str, str]:
    """The settings of the calling session alone, whichever one this server was started in."""
    settings = caller_settings()
    if thread is None:
        return settings
    named = {native_profile(v).session_variable: "" for v in agent_session_values(settings)}
    return {**settings, **named, native_profile(host).session_variable: thread}


def _refusal(code: str, **facts: Any) -> dict[str, Any]:
    return {"status": "REFUSED", "failure_code": code, **refusal_words(code), **facts}


def _for_a_terminal(why: str, line: Sequence[str]) -> _OwnerReply:
    """The refusal of what no call can do, with the line for the person to type."""
    refused = _refusal(tool_lines.TERMINAL_ONLY, next_command=join([*line], shell()))
    return _OwnerReply({**refused, "detail": str(refused["detail"]).format(why=why)})


def _program(workspace: str | Path | None) -> Sequence[str]:
    """What a line for the person starts with, naming the workspace where one is said."""
    return command_prefix() if workspace is None else entry(workspace, full=True)


def _asked_workspace(arguments: Mapping[str, Any], named: Path | None) -> Path | None:
    """The workspace a call goes to: the one it names, there or as its line does, else this
    connection's."""
    said = arguments.get("workspace") or (arguments.get("fields") or {}).get("workspace")
    return Path(str(said)) if said else named


def _opens_for_command(name: str, arguments: Mapping[str, Any]) -> bool:
    """Whether the command can use the ordinary question's place before a workspace is named.

    A stop or cancel goes straight to the control grant even when all ordinary places are held.
    """
    if name not in {"read", "run"} or "command" not in arguments:
        return False
    words, given = tool_lines.asked(arguments)
    if words in {"answer show", "schema show", "search docs", "workspace show"}:
        return False
    return (
        tool_lines.finds_its_folder(words)
        and not tool_lines.stops(words)
        and (name == "run" or tool_lines.effect_of(words) == "reads")
        and not tool_lines.unknown_fields(words, given)
        and tool_lines.only_terminal(words, given) is None
    )


def _command_call(
    name: str,
    arguments: Mapping[str, Any],
    named: Path | None,
    bind: Callable[[Path], AbstractContextManager[None]],
    *,
    line: Line,
    thread: str | None,
    served: _Served | None,
    arrived: float,
    host: str = TERMINAL_SETUP_APP,
    resources: _Resources | None = None,
) -> _OwnerReply:
    """Run the command a `read` or a `run` names as the calling session's own line, or answer with
    the call or the line that does it where this one may not. An answer this server keeps is read
    from `resources`, as its line reads one from a file, and goes on in the workspace and for the
    goal its own call named."""
    words, given = tool_lines.asked(arguments)
    if words == "request":
        chosen = _asked_workspace(arguments, None)
        door = tool_lines.Door(chosen, goal=given.get("goal"))
        document = given.get(
            "document",
            {key: value for key, value in given.items() if key not in {"workspace", "goal"}},
        )
        call = (
            tool_lines.call_of(document, door)
            if isinstance(document, Mapping) and isinstance(document.get("operation"), str)
            else None
        )
        return _OwnerReply(
            _refusal(
                tool_lines.CALL_INVALID,
                detail=worded("local_client.request_retired"),
                next_requests={"replacement": call or tool_lines.call_named("schema show", {})},
            ),
            door=door,
            asked=chosen,
        )
    offline = words == "schema show"
    own = None if offline else _own_workspace(named)
    roots = [Path.cwd(), *([own] if own else [])]
    try:
        fields = tool_lines.settled(words, given, roots)
    except LocalResearchClientError as error:
        return _OwnerReply(_refusal(str(error)))
    chosen = None if offline else _asked_workspace(arguments, None)
    fields.pop("workspace", None)
    deadline = arguments.get("deadline_seconds")
    known = words in tool_lines.names()
    if known and (why := tool_lines.only_terminal(words, fields)):
        program = _program(chosen or named)
        return _for_a_terminal(why, [*program, *tool_lines.line_of(words, fields, None)])
    if step := tool_lines.SETUP.get(words):
        line_of_it = [sys.executable, "-m", f"{__package__}.native_setup", step]
        return _for_a_terminal("it sets this machine up", line_of_it)
    if not known or tool_lines.unknown_fields(words, fields):
        if words in RETIRED_COMMANDS:
            detail = (
                "local_client.bundle_preparation_after_retirement"
                if words in RETIRED_BUNDLE_ROLES
                else "local_client.call_form.detail"
            )
            specified = {**given, **({"workspace": str(chosen)} if chosen is not None else {})}
            return _OwnerReply(
                _refusal(
                    tool_lines.CALL_INVALID,
                    detail=worded(detail),
                    **refused_form(words, specified),
                )
            )
        if command := tool_lines.named_command(words):
            return _OwnerReply(
                _refusal(
                    tool_lines.CALL_INVALID,
                    detail=worded("local_client.call_form.detail"),
                    **({} if known else {"command": command}),
                    **refused_form(command, given if known else None),
                )
            )
        sentence = words[:SENTENCE_CHARACTERS]
        look = {"name": "search_docs", "arguments": {"sentence": sentence}}
        ways = {"search_docs": {"mcp_tool": {"server": tool_lines.SERVER, **look}}}
        return _OwnerReply(
            _refusal(
                tool_lines.CALL_INVALID,
                command=sentence,
                next_requests=ways,
                **({"commands": alike} if (alike := commands_beside(words)) else {}),
            )
        )
    if name == "read" and tool_lines.effect_of(words) != "reads":
        ways = {
            "run": {
                "mcp_tool": {
                    "server": tool_lines.SERVER,
                    "name": "run",
                    "arguments": dict(arguments),
                }
            }
        }
        return _OwnerReply(_refusal(tool_lines.CALL_BY_RUN, next_requests=ways))
    goal, kept = fields.get("goal"), b""
    if resources is not None and "saved_answer" in fields:
        try:
            uri = str(fields["saved_answer"])
            kept, issued = resources.read(uri, named, served=served, chosen=chosen)
        except MCPError as error:
            return _OwnerReply(_refusal(error.error.message, **(error.error.data or {})))
        chosen, goal = chosen or issued.asked, goal or issued.goal
    try:
        asked_of = chosen or named
        at: tuple[Path | None, bool] | dict[str, Any] = (None, False)
        if not offline and tool_lines.effect_of(words) == "reads":
            at = _read_workspace(asked_of, served=served)
        elif not offline:
            sender = None if thread is None else (host, thread)
            asks = not tool_lines.works(words, fields)
            at = _change_workspace(asked_of, served=served, sender=sender, asks=asks)
        if isinstance(at, dict):
            return _OwnerReply(at)
        workspace: Path | None = at[0]
        went = workspace if at[1] and tool_lines.effect_of(words) != "reads" else None
        if at[1] and workspace is not None and went is None and not _may_read(workspace, bind):
            # its line would start one of several
            raise LocalResearchClientError("local_client.workspace_unbound")
    except LocalResearchClientError as error:
        if str(error) != _UNBOUND:
            asked_at = chosen or named
            return _OwnerReply(_local_refusal(error, {"operation": "WORKSPACE_SHOW"}, asked_at))
        workspace = went = None  # the line itself says what it needs one for
    door = tool_lines.Door(workspace, None if chosen else workspace, goal=goal)
    try:
        fields, elsewhere = tool_lines.documents_read(words, fields, roots)
    except LocalResearchClientError as error:
        return _OwnerReply(_local_refusal(error, {"operation": None}, own), door=door)
    if elsewhere is not None:
        detail = str(worded("local_client.mcp_document_elsewhere")).format(file=elsewhere)
        return _OwnerReply(_refusal(tool_lines.CALL_INVALID, detail=detail), door=door)
    call = tool_lines.call_named(words, fields)["mcp_tool"]
    if call["name"] == "wait_task" and deadline is None and "objective" not in fields:
        told = str(worded("local_client.mcp_call_with_a_deadline"))
        ways = {"next": {"mcp_tool": call}}
        return _OwnerReply(
            {"status": "CALL_WITH_A_DEADLINE", "detail": told, "next_requests": ways}, door=door
        )
    if kept:
        fields = {**fields, "saved_answer": tool_lines.turned(json.loads(kept), door)}
    unnamed = chosen is None and tool_lines.effect_of(words) == "reads"
    with (
        TemporaryDirectory(prefix="alphalattice-line-") as scratch,
        one_command(),
        leaves_hosts(unnamed),
    ):
        typed = tool_lines.line_of(words, fields, Path(scratch))
        if workspace is not None:
            typed = [WORKSPACE_OPTION, str(workspace), *typed]

        try:
            with nullcontext() if workspace is None else bind(workspace):
                answer, whole = tool_lines.run_line(
                    typed, _session_settings(thread, host), line, deadline=deadline, arrived=arrived
                )
                key = None if workspace is None else workspace_connection_key(workspace)
        except HostStartRefusal as error:
            answer = _not_started(error, {"operation": None}, workspace)
            return _OwnerReply(answer, door=door)
        except WorkspaceDataRootRefusal as error:
            return _OwnerReply(workspace_data_root_refusal(error), door=door)
    if answer.get("failure_code") in _FORM_REFUSALS:
        answer = {**refused_form(words, fields), **answer}
    if offline and len(_text(answer)) > _SUMMARY_BYTES:
        answer = _bounded_schema(answer, fields)
    # Without the workspace's key no resource can be read back, so none is saved.
    whole = whole if key else None
    return _OwnerReply(answer, b"" if key else None, key, whole, door, chosen, went=went)


def _bounded_schema(answer: dict[str, Any], fields: Mapping[str, Any]) -> dict[str, Any]:
    """Keep whole parts and give every part left out its own offline read."""
    body = answer["data"]
    selected = fields.get("section")
    pick = {
        **{
            key: fields[key]
            for key in ("operation_name", "schema_family", "section")
            if key in fields
        },
        "view": "full",
    }

    def line(of: Mapping[str, Any]) -> list[str]:
        return [*_program(None), *tool_lines.line_of("schema show", of, None)]

    full = line(pick)
    parts = {key: value for key, value in body.items() if key != "schemas"}
    parts.update({f"schemas.{name}": part for name, part in body.get("schemas", {}).items()})
    ways = {"full": {"terminal_command": full}}
    for name, part in parts.items():
        if selected:
            if name == "value":
                ways[str(selected)] = ways["full"]
            continue
        read = {**pick, "section": name}
        ways[name] = (
            tool_lines.call_named("schema show", read)
            if len(_text({"value": part})) < _SUMMARY_BYTES - 1024
            else {"terminal_command": line(read)}
        )
    sections: dict[str, Any] = {}
    shown = {
        **answer,
        "data": sections,
        "representation": _SUMMARY,
        "omitted_sections": [],
        "summary_detail": worded(
            "local_client.schema_show_more", slots={"command": join(full, shell(), native=True)}
        ),
        "next_requests": ways,
    }
    index = {}
    if "operation_fields" in body:
        if "family" not in body:
            index["families"] = list(schema_families())
        index["operations"] = sorted(body["operation_fields"])
    for key, value in (*index.items(), *parts.items()):
        parent = sections.setdefault("schemas", {}) if key.startswith("schemas.") else sections
        name = key.removeprefix("schemas.")
        parent[name] = value
        if len(_text(shown)) > _SUMMARY_BYTES - 256:
            parent.pop(name)
            if key in parts:
                shown["omitted_sections"].append(
                    str(selected) if selected and key == "value" else key
                )
        else:
            ways.pop(str(selected) if selected and key == "value" else key, None)
    if not sections.get("schemas"):
        sections.pop("schemas", None)
    return shown


def _command_answer(
    name: str, arguments: Mapping[str, Any], *before: Any, **settings: Any
) -> _OwnerReply:
    """What a `read` or a `run` is answered with: its command's own answer, and beside a refusal of
    a person's yes the question again, each of its answers a whole call."""
    reply = _command_call(name, arguments, *before, **settings)
    if put := json.loads(reply.whole).get("person_questions") if reply.whole else None:
        reply = reply._replace(answer={**reply.answer, "person_questions": put})  # a print cuts it
    if (code := refusal_code(reply.answer)) is None:
        return reply
    if code == _UNBOUND and name == "read":
        unbound = LocalResearchClientError("local_client.workspace_unbound")
        told = _none_to_read() or _local_refusal(unbound, {"operation": None}, None)
        return _OwnerReply(told, door=reply.door)
    same = {key: arguments[key] for key in ("workspace", "deadline_seconds") if key in arguments}

    def read(fields: dict[str, str]) -> dict[str, Any]:
        asked = {"command": "decision list", "fields": fields, **same}
        found = _command_call("read", asked, *before, **settings)
        return json.loads(found.whole) if found.whole else found.answer

    words, given = tool_lines.asked(arguments)
    fields = tool_lines.settled(words, given)
    return reply._replace(answer=tool_lines.asked_again(words, fields, reply.answer, read))


def _lead_step(
    named: Path | None,
    bind: Callable[[Path], AbstractContextManager[None]],
    arguments: dict[str, Any],
    *,
    line: Line,
    thread: str | None,
    served: _Served | None,
    arrived: float,
    host: str = TERMINAL_SETUP_APP,
) -> _OwnerReply:
    """Run a next step of several requests in this server as the calling session's own command."""
    step = arguments["step"]
    if step["command"] not in STEPS:  # a wait, which an open first use has no part in
        fields = {key: value for key, value in step.items() if key != "command"}
        asked = {**arguments, "command": step["command"], "fields": fields}
        return _command_call(
            "read",
            asked,
            named,
            bind,
            line=line,
            thread=thread,
            served=served,
            host=host,
            arrived=arrived,
        )
    document = {"operation": "GOAL_SHOW"}
    workspace: Path | None = None
    whole: list[bytes] = []
    with one_command():
        try:
            sender = None if thread is None else (host, thread)
            asked_of = _asked_workspace(arguments, named)
            selected = _change_workspace(asked_of, served=served, sender=sender)
            if isinstance(selected, dict):
                return _OwnerReply(selected)
            workspace, unnamed = selected
            with bind(workspace):
                answer = take(
                    step,
                    workspace,
                    float(arguments["deadline_seconds"]),
                    _session_settings(thread, host),
                    arrived=arrived,
                    read=LocalResearchClient(workspace, require_current_build=True).request,
                    run=line,
                    whole=whole,
                )
                key = workspace_connection_key(workspace)
                covered = NOT_COVERED not in (answer.get("failure_code"), answer.get("refused"))
                door = tool_lines.Door(workspace, unasked=covered, goal=step.get("goal"))
                went = workspace if unnamed else None
                return _OwnerReply(answer, None, key, whole[0] if whole else None, door, went=went)
        except WorkspaceDataRootRefusal as error:
            return _OwnerReply(workspace_data_root_refusal(error))
        except LocalResearchClientError as error:
            return _OwnerReply(_local_refusal(error, document, workspace))


def _request(
    named: Path | None,
    bind: Callable[[Path], AbstractContextManager[None]],
    document: dict[str, Any],
    *,
    deadline: float | None = None,
    progress: Callable[[int, int], None] | None = None,
    approval_task_id: str | None = None,
    served: _Served | None = None,
    tool: tuple[str, dict[str, Any]] | None = None,
    sender: tuple[str, str] | None = None,
) -> _OwnerReply:
    """Open this invocation's Host contact and send its operation or bounded status reads.

    `served` is the workspace this server's own `serve_workspace` started or reused. A bounded
    wait whose Session has no binding at all waits there: a Codex turn's sandbox keeps its
    Session from binding, and the 12-14 Luna lead's `wait_task` was refused unbound on both days
    and polled a CLI wait instead. An unbound read uses the workspace this server served
    or the one the project recorded, whose Host its call may have started (`opened_by_a_read`); an
    unbound change does where the two can only mean one (`_change_workspace`). A read whose call
    names no workspace leaves the Host it finds, whatever led there, a binding too."""
    workspace: Path | None = None
    recorded_read = False
    retry = None
    if tool is not None and tool[0] in tool_lines.GOES_WHERE_NAMED:
        named = _asked_workspace(tool[1], named)
    elif tool is not None and tool[0] in _COMPOSED_RETRIES:
        retry = tool[1].get("workspace")
    chosen = tool is not None and tool[1].get("workspace")
    with one_command(), leaves_hosts(document["operation"] in READ_OPERATIONS and not chosen):
        try:
            # A specialist's submit is routed by its bundle, as the CLI routes it: the bundle's
            # workspace when no binding names one, and a binding that names another is refused.
            directory = _bundle_directory(document)
            try:
                if document["operation"] in READ_OPERATIONS:
                    selected = _read_workspace(named, directory, served=served)
                else:
                    asks = document["operation"] in _ASKING_OPERATIONS
                    selected = _change_workspace(
                        named, directory, served=served, sender=sender, asks=asks
                    )
                if isinstance(selected, dict):
                    return _OwnerReply(selected)
                workspace, recorded_read = selected
            except LocalResearchClientError as error:
                if retry is not None and error.workspace_absence is not None:
                    _, offered = workspace_absence_recovery(
                        error.workspace_absence, str(worded(str(error)))
                    )
                    if offered is None or str(offered) != retry:
                        raise
                    workspace, _, _ = _workspace(offered, directory)
                else:
                    raise
            if retry is not None and str(workspace.resolve()) != retry:
                raise LocalResearchClientError("local_client.workspace_mismatch")
            raw: bytes | None
            with bind(workspace):
                if deadline is not None:
                    # A bounded observation uses the current endpoint. The attaching tools
                    # have the launcher's own readiness allowance.
                    answer, raw = _wait_task(
                        LocalResearchClient(workspace, require_current_build=True),
                        document,
                        deadline,
                        progress,
                    )
                    if answer.get("lifecycle") in _WAITING_LIFECYCLES:
                        answer = _waits_on(answer, workspace, str(document["task_id"]))
                elif document["operation"] == "REFLECTION_READ":
                    answer = LocalResearchClient(workspace, require_current_build=True).request(
                        document
                    )
                    raw = None  # the bounded digest fits inline and needs no saved-answer resource
                else:
                    client = (
                        LocalResearchClient(workspace, require_current_build=True)
                        if recorded_read
                        else attached(workspace)
                    )
                    client.sender = sender
                    if approval_task_id is not None:
                        answer, raw = _issue_result(client, document, approval_task_id)
                    else:
                        answer, raw = client.exchange(document)
                        page = report_page(workspace, document, answer)
                        answer, unwritten = pages_apart(workspace, document, answer, page)
                        answer |= page
                        waits = own_wait(document, outcome_of(answer), answer, argparse.Namespace())
                        if waits:  # as its command's answer offers it
                            onward = join([*entry(workspace), *waits], shell())
                            answer["next_commands"] = {
                                "wait": onward,
                                **(answer.get("next_commands") or {}),
                            }
                        if unwritten:  # the owner's outcome stands, its page's failure beside it
                            refusal = client_refusal(PAGE_REFUSED)
                            answer["local_failure"] = {
                                "failure_code": PAGE_REFUSED,
                                "detail": refusal.detail,
                                "next_action": refusal.next_action,
                            }
                key = workspace_connection_key(workspace)
                door = tool_lines.Door(workspace)
                changed = recorded_read and document["operation"] not in READ_OPERATIONS
                went = workspace if changed else None
                return _OwnerReply(answer, raw, key, door=door, sent=document, went=went)
        except HostStartRefusal as error:
            return _OwnerReply(_not_started(error, document, workspace))
        except WorkspaceDataRootRefusal as error:
            return _OwnerReply(workspace_data_root_refusal(error))
        except LocalResearchClientError as error:
            unbound_read = str(error) == _UNBOUND and document["operation"] in READ_OPERATIONS
            if unbound_read and (told := _none_to_read()):
                return _OwnerReply(told)
            return _OwnerReply(
                _local_refusal(
                    error,
                    document,
                    workspace,
                    tool,
                    recorded_read=recorded_read,
                )
            )


class _SavedResource(NamedTuple):
    """One issued answer's owner scope, file and exact byte identity."""

    workspace_key: str
    path: Path
    size: int
    digest: str
    asked: Path | None = None
    """The workspace its call named; else the connection's own."""
    goal: str | None = None
    """The goal its call named, which its own next steps keep."""


def _resource_refusal(code: str, *, elsewhere: bool = False) -> MCPError:
    """Report an unreadable resource, or explain why another connection cannot open it."""
    detail = {"detail": worded("local_client.mcp_answer_elsewhere")} if elsewhere else None
    return MCPError(_RESOURCE_NOT_FOUND, code, data=detail)


def _answer_address(uri: str) -> bool:
    """Recognize the opaque address format without inferring which question produced it."""
    try:
        identifier = UUID(uri.removeprefix(tool_lines.ANSWERS_AT))
    except ValueError:
        return False
    return uri == f"{tool_lines.ANSWERS_AT}{identifier}"


class _Resources:
    """Keep a bounded set of immutable saved answers for this stdio session."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.issued: dict[str, _SavedResource] = {}
        self.lock = Lock()

    def save(self, reply: _OwnerReply) -> str:
        """Issue an opaque URI for the exact bytes the CLI would save."""
        from alphalattice.control.workspace_runtime.verified_facts import (  # lazy: DuckDB
            write_sealed_file,
        )

        assert reply.workspace_key is not None
        key = str(uuid4())
        uri = f"{tool_lines.ANSWERS_AT}{key}"
        path = self.root / f"{key}.json"
        payload = reply.whole or saved_answer_json(reply.answer)
        digest = write_sealed_file(path, payload)
        resource = _SavedResource(
            reply.workspace_key, path, len(payload), digest, reply.asked, reply.door.goal
        )
        with self.lock:
            self.issued[uri] = resource
            if len(self.issued) > _RESOURCE_SLOTS:
                self.issued.pop(next(iter(self.issued))).path.unlink(missing_ok=True)
        return uri

    def read(
        self,
        uri: str,
        named: Path | None,
        *,
        served: _Served | None = None,
        chosen: Path | None = None,
    ) -> tuple[bytes, _SavedResource]:
        """Read an issued snapshot through the saved-answer owner in its original scope: the
        workspace its reader has `chosen`, else the one its own call named, else this connection's.
        With it, what it was issued as."""
        with self.lock:
            issued = self.issued.get(uri)
        if issued is None and _answer_address(uri):
            raise _resource_refusal("local_client.document_missing", elsewhere=True)
        scope = chosen or (None if issued is None else issued.asked) or named
        try:
            selected = _read_workspace(scope, served=served)
        except (LocalResearchClientError, WorkspaceDataRootRefusal) as error:
            raise _resource_refusal("local_client.workspace_mismatch") from error
        if isinstance(selected, dict):
            raise _resource_refusal("local_client.workspace_mismatch")
        workspace, _ = selected
        with self.lock:
            resource = self.issued.get(uri)
            if resource is None:
                raise _resource_refusal("local_client.document_missing")
            if workspace_connection_key(workspace) != resource.workspace_key:
                raise _resource_refusal("local_client.workspace_mismatch")
            try:
                body = saved_answer_bytes(resource.path, size=resource.size, digest=resource.digest)
                return body, resource
            except LocalResearchClientError as error:
                raise _resource_refusal(str(error)) from error


def _head(name: str, document: Mapping[str, Any]) -> answer_heads.Head | None:
    """The row of the command this tool answers as, whose answer it cuts to the same head."""
    if name == "wait_task":
        return answer_heads.HEADS[("activity", "wait")]
    commands = command_table()["commands"].items()
    words = next((said for said, sent in commands if document.get("operation") in sent), "")
    return answer_heads.HEADS.get(tuple(words.split()))


def _tool_result(
    reply: _OwnerReply,
    resources: _Resources,
    head: answer_heads.Head | None = None,
    *,
    name: str = "",
) -> types.CallToolResult:
    answer = delivery_record(reply.answer)
    if reply.whole is not None:
        answer = {**answer, "resource_uri": resources.save(reply)}
    if code := refusal_code(answer):
        answer = worded_refusal({**answer, "failure_code": code})
    answer = tool_lines.turned(answer, reply.door)
    if reply.went is not None:
        answer = {"workspace": str(reply.went), **answer}
    if reply.whole is not None:
        answer = _with_replies(answer, reply)
    if answer.get("status") is None:
        answer["status"] = "OK"  # an owner's plain read says none
    leads = head.leads if head else ()
    if reply.raw is not None and (head or len(_text(answer)) > _SUMMARY_BYTES):
        answer = tool_lines.fitted(answer, leads, _STEP_BYTES)
    if head and reply.raw is not None:
        top: dict[str, Any] = {key: answer[key] for key in _SUMMARY_FIELDS if key in answer}
        drawn = answer_heads.draw(
            {**top, "representation": _SUMMARY, "data": answer},
            head,
            room=answer_heads.PRINT_BYTES - _RESOURCE_BYTES,
        )
        answer = {"summary" if key == "data" else key: part for key, part in drawn.items()}
        if drawn["omitted_sections"]:
            answer["resource_uri"] = resources.save(reply)
    if not head and reply.raw is not None and len(_text(answer)) > _SUMMARY_BYTES:
        uri = answer.pop("resource_uri", None) or resources.save(reply)
        summary: dict[str, Any] = {
            **{key: answer[key] for key in _SUMMARY_FIELDS if key in answer},
            "representation": _SUMMARY,
            "resource_uri": uri,
        }
        body = {key: value for key, value in answer.items() if key not in summary}
        compact = compact_display(body, budget=_SUMMARY_BYTES - len(_text(summary)) - 256)
        answer = {**summary, "summary": compact["data"]}
        if len(_text(answer)) > _SUMMARY_BYTES:
            answer = summary
    answer = _goes_on_from_what_it_shows(answer, reply)
    answer = {key: value for key, value in answer.items() if value is not None}
    if code is None and answer.get("next_requests") and outcome_of(answer) in {"OK", "PENDING"}:
        answer = laid_out(
            answer,
            room=(answer_heads.PRINT_BYTES if head else _SUMMARY_BYTES) - len(_text(answer)),
            measure=lambda value: len(_text(value)),
        )
    if name in _GIVES and not _GIVES[name].is_valid(answer):
        # The app raises where an answer breaks its tool's schema, and the answer is lost to it.
        _LOGGER.error("mcp_answer_breaks_its_schema: %s", name)
        answer = {key: answer[key] for key in _SMALLEST if key in answer}
        answer["status"] = str(answer["status"])
    return types.CallToolResult(
        is_error=code is not None,
        structured_content=answer,
        content=[types.TextContent(type="text", text=json.dumps(answer, ensure_ascii=False))],
    )


def _goes_on_from_what_it_shows(answer: dict[str, Any], reply: _OwnerReply) -> dict[str, Any]:
    """A committee member's answer whose next wait starts before the first message it was not shown
    whole, as the command's own print has it."""
    wait = (answer.get("next_requests") or {}).get("wait") or {}
    step = wait.get("mcp_tool", {}).get("arguments", {}).get("step") or {}
    if reply.sent is None or "seen" not in step:
        return answer
    part = next((answer[key] for key in ("summary", "data") if key in answer), answer)
    asked = int(reply.sent.get("committee_seen") or 0)
    seen = member_cursor(asked, reply.answer, delivered_messages(part, reply.answer))
    call = {**wait["mcp_tool"], "arguments": {**wait["mcp_tool"]["arguments"]}}
    call["arguments"]["step"] = {**step, "seen": str(seen)}
    ways = {**answer["next_requests"], "wait": {**wait, "mcp_tool": call}}
    return {**answer, "next_requests": ways}


def _with_replies(answer: dict[str, Any], reply: _OwnerReply) -> dict[str, Any]:
    """A command's printed answer with what its print left out, as this server gives it: the calls
    only its whole answer holds, and where each other part is read."""
    assert reply.whole is not None
    told = {**answer}
    ways = told.get("next_requests") or {}
    if (not ways or b'"relay"' in reply.whole) and told.get(
        "failure_code"
    ) != tool_lines.TERMINAL_ONLY:
        more = tool_lines.unprinted(json.loads(reply.whole), reply.door, bool(ways))
        told["next_requests"] = {**ways, **more} or None
        if more and isinstance(left := told.get("omitted_sections"), list):
            told["omitted_sections"] = [
                one for one in left if not one.endswith((".relay", ".yes_but"))
            ]
    if "summary_detail" in told:
        told["summary_detail"] = worded("local_client.mcp_whole_answer")
    return told


def _text(answer: Mapping[str, Any]) -> bytes:
    return json.dumps(answer, ensure_ascii=False).encode("utf-8")


_INSTALLATION: Final = Path(__file__).resolve().parents[2]
"""This server's installation: the alphalattice package's folder, whose code a held start runs."""


def serve_target(
    arguments: dict[str, Any],
    *,
    cwd: Path,
    leaves: bool = False,
    installation: Path = _INSTALLATION,
    reuse: Callable[[Path, Path | None], dict[str, Any] | None] | None = None,
) -> tuple[Path, Path | None] | dict[str, Any]:
    """The workspace `serve_workspace` starts and the data root it gives a new one, or the
    refusal: the agent names only a workspace, inside the folder it opened (``cwd``), or none or
    that folder itself, which its launch reads as that project's own first use when no record
    names it; the root is the workspace's recorded one, refused when missing, or for a new
    workspace the one the data-root owner gives it (`held_serve_data_root`).

    A matching serving Host can answer before launch is considered. Starting from an installation
    inside the opened folder is refused because the turn can write that code."""
    project = cwd.resolve()
    target = _serve_location(arguments, project, leaves)
    if reuse is not None and isinstance(target, tuple) and (answer := reuse(*target)) is not None:
        return answer
    if resolved_path(installation).is_relative_to(path_spelling(project)):
        workspace = target[0] if isinstance(target, tuple) else project
        terminal = terminal_serve_command(workspace, port=arguments.get("port", 0))
        terminal += [
            flag
            for name, flag in (("resident", "--resident"), ("no_resident", "--no-resident"))
            if arguments.get(name)
        ]
        words = refusal_words(INSTALLATION_INSIDE_PROJECT)
        return {
            "status": "REFUSED",
            "failure_code": INSTALLATION_INSIDE_PROJECT,
            "installation": str(installation),
            **words,
            "detail": str(words["detail"]).format(
                installation=installation, project=project, command=join(terminal, shell())
            ),
        }
    return target


def _serve_location(
    arguments: dict[str, Any], project: Path, leaves: bool
) -> tuple[Path, Path | None] | dict[str, Any]:
    """Resolve the intended workspace and its data root: a new one's under the opened project where
    its Host is held, and this process's own, as a terminal's start takes, where it `leaves`."""
    workspace = (project / arguments.get("workspace", "")).resolve()
    if workspace == project:
        recorded = _recorded_workspace(project)
        if isinstance(recorded, dict):
            return recorded
        if recorded is None:  # its launch takes the project's own first use, or refuses
            return project, None
        workspace = recorded
    workspace = moved_from(workspace) or workspace
    if workspace in question_homes(project):
        root = workspace.parents[1]  # a held start inherits none, so it is always told
        return workspace, None if leaves and root == data_root().resolve() else root
    if not (workspace_in_project(workspace, project) and holds_its_manifest(workspace)):
        words = refusal_words(WORKSPACE_OUTSIDE_PROJECT)
        return {
            "status": "REFUSED",
            "failure_code": WORKSPACE_OUTSIDE_PROJECT,
            "workspace": str(workspace),
            **words,
            "detail": str(words["detail"]).format(project=project),
        }
    try:
        root = recorded_data_root(workspace)
        if root is not None and not restored_and_unopened(workspace):
            resolve_workspace_data_root(root)  # its launch drops an inherited root unsaid
        return workspace, held_serve_data_root(workspace, workspace if leaves else project)
    except WorkspaceDataRootRefusal as error:
        return workspace_data_root_refusal(error)


def _recorded_workspace(project: Path) -> Path | dict[str, Any] | None:
    """The research workspace the project recorded when its first use opened, None where it
    recorded none, or the refusal of a record this product cannot read or whose workspace's own
    manifest is reached by a link."""
    try:
        recorded = recorded_research_workspace(project)
        if recorded is None or holds_its_manifest(recorded):
            return recorded
        code = RECORD_UNREADABLE
    except ValueError as error:
        code = str(error)
    words = refusal_words(code)
    return {
        "status": "REFUSED",
        "failure_code": code,
        **words,
        "detail": str(words["detail"]).format(project=project),
    }


def _project_workspace() -> Path | dict[str, Any] | None:
    """The opened project's own workspace: the one it recorded, or its refusal; where it recorded
    none, the one that stands in it. None where none or several stand."""
    project = Path.cwd()
    own = _recorded_workspace(project) or asked_workspace(project)
    if isinstance(own, Path) and not (own / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file():
        return None
    return own


def served_answer(workspace: Path, status: int, printed: str) -> dict[str, Any]:
    """What a held start's launch printed, as the tool's answer: STARTED with the launch line
    and the Workbench step, or the launch's own reuse or refusal; beside it, the project's
    unfinished first use, whose workspace the launch went on to."""
    lines = printed.splitlines()
    if lines and lines[0].startswith(f'{{"{FIRST_USE_NOTICE}": '):
        notice = json.loads(lines[0])
        resumed = Path(notice[FIRST_USE_NOTICE]["workspace"])
        return {**served_answer(resumed, status, "\n".join(lines[1:])), **notice}
    if len(lines) == 1 and lines[0].startswith("{"):
        answer = json.loads(lines[0])
        if isinstance(answer, dict):
            return answer
    if status in _STARTED:
        return {
            "status": "STARTED",
            "workspace": str(workspace),
            "lines": lines,
            "detail": str(worded("host.open_the_workbench")),
        }
    return {
        "status": "REFUSED",
        "failure_code": "local_web.service_not_started",
        "workspace": str(workspace),
        "lines": lines,
        "next_action": "READ_THE_HOST_LOG",
    }


def serve_workspace(
    arguments: dict[str, Any], *, cwd: Path, client: str | None = None
) -> dict[str, Any]:
    """Start or reuse the named workspace's Host (`serve_target`) and answer with what its launch
    printed (`served_answer`), and with how long it goes on. The serve's own checks, the daily road
    among them, are the CLI's."""
    if standing_workspaces(cwd):
        return _served_workspace(arguments, cwd=cwd, client=client)
    try:
        with one_start(cwd):
            return _served_workspace(arguments, cwd=cwd, client=client)
    except LocalResearchClientError as pending:
        return _refusal(str(pending))


def _served_workspace(
    arguments: dict[str, Any], *, cwd: Path, client: str | None
) -> dict[str, Any]:
    leaves = not holds_its_host(client)
    target = serve_target(arguments, cwd=cwd, reuse=_reuse_serving_host, leaves=leaves)
    if isinstance(target, dict):
        return target
    workspace, root = target
    settings = {name: arguments[name] for name in _START_SETTINGS if name in arguments}
    answer = _launched(workspace, root, leaves, **settings)
    project = cwd.resolve()
    if answer["status"] != "STARTED" or FIRST_USE_NOTICE in answer or _recorded_workspace(project):
        return answer
    from .goals import first_use_begins  # lazy: a project's first start

    own = workspace if project_asked_in(workspace) is None else None
    begins = first_use_begins(project, own, host=mcp_client_app(client).host_id)
    return {**answer, **begins, "detail": f"{begins['detail']} {answer['detail']}"}


_START_SETTINGS: Final = ("port", "resident", "no_resident")


def _launched(workspace: Path, root: Path | None, leaves: bool, **settings: Any) -> dict[str, Any]:
    """Start this workspace's Host, and say with a start how long it goes on."""
    status, printed = serve_held(workspace, root, may_leave=leaves, **settings)
    answer = served_answer(workspace, status, printed)
    if answer["status"] == "STARTED":
        with_us = not leaves or status == HostStartOutcome.HELD
        answer["lives"] = str(worded(f"host.lives.{'with' if with_us else 'after'}_the_app"))
    return answer


def _reuse_serving_host(workspace: Path, root: Path | None) -> dict[str, Any] | None:
    """Read the authenticated Host of this workspace without launching or retiring one."""
    contact = connect_current_host(workspace, LATE_HOST_PROBE_SECONDS, root=root)
    verified = confirm_host_activity(contact, agent_provenance_headers(process_config().public))
    return serving_answer(verified)


def opened_by_a_read(
    named: Path | None, served: _Served | None, client: str | None
) -> dict[str, Any] | None:
    """What a read that names no workspace does first: start the Host of the one workspace that
    stands inside the project, where it is the one read and no Host of any build has it or its data
    root. None where nothing is started, and the read says itself what it finds. What was started is
    no choice: the next call that names none looks again."""
    with suppress(LocalResearchClientError, DataRootInvalid, OSError):  # the read says it itself
        at = _read_workspace(named, served=served)
        if isinstance(at, dict) or not at[1] or not _stands_alone(at[0]):
            return None
        leaves = not holds_its_host(client)
        target = serve_target({"workspace": str(at[0])}, cwd=Path.cwd(), leaves=leaves)
        if not isinstance(target, dict) and _host_found(*target) == "ABSENT":
            with leaves_hosts():  # one that has come since the look is found by the launch itself
                return _launched(*target, leaves)
    return None


def _may_read(workspace: Path, bind: Callable[[Path], AbstractContextManager[None]]) -> bool:
    """Whether the line of a read that names no workspace may run in the one it found, which starts
    a Host where none has it: only of one that stands alone (`opened_by_a_read`)."""
    try:
        with bind(workspace):
            found = _host_found(workspace, None)
    except DataRootInvalid:
        return True  # the line refuses it by name before it asks for a Host
    except OSError:
        return False
    return found != "ABSENT" or _stands_alone(workspace)


def _stands_alone(workspace: Path) -> bool:
    """Whether this is the one workspace that stands, inside the project and not the project's own
    folder, whose start would be a first use's."""
    project = Path.cwd().resolve()
    inside = workspace_in_project(workspace.resolve(), project)
    standing = standing_workspaces(project)
    if not standing:
        return workspace.resolve() in question_homes(project)
    return inside and standing == [workspace.resolve()]


def _host_found(workspace: Path, root: Path | None) -> str:
    """How this workspace's Host answers, of this build or another: it is asked and never retired.
    One that has only the data root holds it as well."""
    at = (data_root() if root is None else root).resolve()
    contact = connect_current_host(workspace, LATE_HOST_PROBE_SECONDS, root=at)
    if contact.exchange is not None:
        contact.exchange.close()
    return "OCCUPIED" if contact.status == "ABSENT" and host_lease_held(at) else contact.status


def opened_by_a_question(
    named: Path | None, served: _Served | None, client: str | None, *, by_line: bool = False
) -> dict[str, Any] | None:
    """What a question about names does first in a folder nobody has opened: start or reuse the Host
    of its project's own workspace, and make it where there is none (`question_workspace`). None
    where the server or the session names a workspace, or where the question refuses by itself.
    A command sent as a line finds an enclosing workspace through the line's own lookup."""
    if named is not None:
        return None
    try:
        _workspace(None)
        return None
    except LocalResearchClientError as error:
        if str(error).partition(":")[0] not in (_UNBOUND, _UNVERIFIED):
            return None
    project = Path.cwd().resolve()
    at = served.workspace if served is not None else _recorded_workspace(project)
    if (
        at is None
        and by_line
        and any(one in project.parents for one in workspaces_here(project)[0])
    ):
        return None
    if at is None and not standing_workspaces(project):
        try:
            with one_start(project):
                return _opened_for(asked_workspace(project, held=holds_its_host(client)), client)
        except LocalResearchClientError as pending:
            return _refusal(str(pending))
    return _opened_for(at or asked_workspace(project), client)


def _opened_for(at: Path | dict[str, Any] | None, client: str | None) -> dict[str, Any] | None:
    """The Host of the workspace a question goes to, started where it has none, and said once."""
    project = Path.cwd().resolve()
    if at is None or isinstance(at, dict):
        return at
    new = not (at / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file()
    if new and at in question_homes(project):
        keep_question_home(at, project)
    with leaves_hosts():
        answer = _served_workspace({"workspace": str(at)}, cwd=project, client=client)
    if new and answer["status"] in _SERVING:
        said = str(worded("local_client.workspace_opened")).format(workspace=at)
        return {**answer, "opened": said}
    return answer


def _none_to_read() -> dict[str, Any] | None:
    """What a read is told in a project that holds no workspace, or several with their names, each
    with the call that opens it; None where one stands, whose own refusal is told."""
    project = Path.cwd().resolve()
    standing = standing_workspaces(project)
    if len(standing) == 1:
        return None
    code = "local_client.several_workspaces" if standing else "local_client.no_workspace"
    offered = {
        one.relative_to(project).as_posix(): {
            "mcp_tool": {
                "server": "alphalattice",
                "name": "serve_workspace",
                "arguments": {"workspace": str(one)},
            }
        }
        for one in standing
    }
    return {
        "status": "SEVERAL_WORKSPACES" if standing else "NO_WORKSPACE",
        "detail": str(worded(code)).format(project=project),
        "workspaces": [str(one) for one in standing],
        **({"next_requests": offered} if offered else {}),
    }


def _started_here(workspace: Path) -> HostStartOutcome:
    """Start the Host of a workspace this server's caller named or is bound to; a launch refused
    says its own reason."""
    status, printed = serve_held(workspace, data_root().resolve(), may_leave=True)
    answer = served_answer(workspace, status, printed)
    if answer["status"] in _SERVING:
        return HostStartOutcome.READY
    raise HostStartRefusal(answer)


_STARTED: Final = frozenset({int(HostStartOutcome.READY), int(HostStartOutcome.HELD)})
_SERVING: Final = frozenset({"STARTED", "ALREADY_SERVING"})
_UNBOUND: Final = "local_client.workspace_unbound"
_UNVERIFIED: Final = "local_client.workspace_binding_unverified"


WORKSPACE_OUTSIDE_PROJECT: Final = "local_client.workspace_outside_project"
"""A start named a workspace outside the folder its agent opened."""
INSTALLATION_INSIDE_PROJECT: Final = "local_client.installation_inside_project"
"""A held start whose own installation lies inside the folder its agent opened."""


def holds_its_host(client: str | None) -> bool:
    """Whether this server holds each Host it starts: on Windows for an app whose turns run in a
    sandbox the Host must not share. Every other leaves this server where the system lets it."""
    return os.name == "nt" and bool(mcp_client_app(client).behavior.windows_server_start)


@contextmanager
def first_told(told: set[str], agent: str | None) -> Iterator[bool]:
    """Whether this answer is the one that tells an agent what it is told once. The look takes the
    mark, so of two answers made at once one tells it; an answer that never came gives it back. An
    agent that its app does not name has no mark, and is told each time."""
    if agent is None or agent in told:
        yield agent is None
        return
    told.add(agent)
    try:
        yield True
    except BaseException:
        told.discard(agent)
        raise


def agent_thread(metadata: Mapping[str, Any] | None) -> str | None:
    """The agent a call comes from, where its app gives its thread with the call, as Codex does."""
    thread = (metadata or {}).get("threadId")
    return thread if isinstance(thread, str) else None


def member_session(
    client: str | None, metadata: Mapping[str, Any] | None, arguments: Mapping[str, Any]
) -> tuple[str, str] | None:
    """The session a keyed call or a lead's step comes from: Codex starts one server for a session
    and its agents, whose environment names none of them, and gives the thread with each call."""
    thread = agent_thread(metadata)
    if not {"committee_key", "step", "command"} & arguments.keys() or thread is None:
        return None
    app = mcp_client_app(client)
    return (app.host_id, thread) if app.behavior.mcp_session_tools else None


_SENT_HERE: Final = (
    "Send a command with a tool of this server, no shell needed: `run`, or `read` for one that "
    "changes nothing, with its words in `command` and its values in `fields`."
)


def _sent_here(told: dict[str, Any]) -> dict[str, Any]:
    """An answer as an app reads it: beside the commands it found, how one is sent here."""
    if not any("commands" in one for one in told["found"]):
        return told
    return {**told, "send_here": _SENT_HERE}


def _looked_up(
    named: Path | None,
    bind: Callable[[Path], AbstractContextManager[None]],
    sentence: str,
    *,
    served: _Served | None,
) -> dict[str, Any]:
    """The product's own answer to a sentence, made in this process; the workspace this
    connection reads, where it has one that opens, adds its lessons."""
    from alphalattice.interface.local_application import search_docs  # lazy: the first question

    def looked(at: Path | None = None) -> dict[str, Any]:
        def sent(told: dict[str, Any]) -> int:  # with how a command is sent
            return len(json.dumps(_sent_here(told), ensure_ascii=False).encode())

        return _sent_here(search_docs.answer(sentence, needs, workspace=at, sent=sent))

    with suppress(LocalResearchClientError, WorkspaceDataRootRefusal):
        at = _read_workspace(named, served=served)
        if not isinstance(at, dict):
            with bind(at[0]):
                return looked(at[0])
    return looked()


def _shown_to(
    named: Path | None,
    bind: Callable[[Path], AbstractContextManager[None]],
    *,
    served: _Served | None,
) -> _OwnerReply:
    """What the person has open, asked of the Host this connection reads; no file keeps it."""
    at: tuple[Path, bool] | dict[str, Any] | None = None
    try:
        at = _read_workspace(named, served=served)
        if isinstance(at, dict):
            return _OwnerReply(at)
        with bind(at[0]):
            return _OwnerReply(LocalResearchClient(at[0]).workbench_show())
    except LocalResearchClientError as error:
        workspace = at[0] if isinstance(at, tuple) else named
        return _OwnerReply(_local_refusal(error, {"operation": "WORKSPACE_SHOW"}, workspace))


def tool_history_fields(name: str) -> tuple[str, ...]:
    """Read the field names from the same declaration the server validates."""
    return tuple(TOOLS[name][2]["properties"]) if name in TOOLS else ()


def _record_tool_refusal(
    name: str,
    named: Path | None,
    bind: Callable[[Path], AbstractContextManager[None]],
    *,
    served: _Served | None,
) -> None:
    """Close a locally refused call at the workspace's existing Host, if one is serving."""
    with suppress(LocalResearchClientError, WorkspaceDataRootRefusal, OSError, ValueError):
        selected = _read_workspace(named, served=served)
        if isinstance(selected, dict):
            return
        operation = TOOLS[name][0] if name in TOOLS else ""
        command_words = next(
            (form for form, ops in command_table()["commands"].items() if operation in ops),
            "unknown",
        )
        with bind(selected[0]):
            environ = dict(cli_invocation.environment())
            token = call_span.CALL.set(None)
            try:
                call_span.begin(environ, command_words, inputs={"values": {}, "left_out": []})
                call_span.at(selected[0])
                call_span.end(environ, 1, why="local_client.usage_invalid")
            finally:
                call_span.CALL.reset(token)


def _across_fields(name: str, arguments: Mapping[str, Any]) -> list[tuple[str, str]]:
    """What is wrong in a call that its tool's schema does not say, or says in no words of a
    person's: fields that go together or never do, and a number JSON writes in two ways."""
    told: list[tuple[str, str]] = []
    if name == "run" and "document" in arguments:
        beside = sorted({"command", "fields", "deadline_seconds"} & {*arguments})
        told = [(one, f"`{one}` cannot be given beside `document`.") for one in beside]
    elif name == "run" and "command" not in arguments:
        told = [("command", "`command` is missing.")]
    elif name == "wait_task" and ("task_id" in arguments) == ("step" in arguments):
        told = [("task_id", "`task_id` or `step` is needed, one of them alone.")]
    elif name == "serve_workspace" and arguments.get("resident") and arguments.get("no_resident"):
        told = [("resident", "`resident` and `no_resident` cannot both be given.")]
    if type(arguments.get("limit")) is float:
        told.append(("limit", "`limit` has to be a whole number."))
    deadline = arguments.get("deadline_seconds")
    if type(deadline) is float and not isfinite(deadline):
        told.append(("deadline_seconds", "`deadline_seconds` has to be a number of seconds."))
    return told


def _form_refused(name: str, arguments: dict[str, Any]) -> tool_forms.FormRefused | None:
    """What is wrong in a known tool's call, every field of it at once: the list a client reads
    says no field's limits. None where the call is one the tool takes."""
    errors = _VALIDATORS[name].iter_errors(arguments)
    if name == "run":  # its two ways are said by `_across_fields`
        errors = (one for one in errors if one.validator != "oneOf")
    told = dict(_across_fields(name, arguments))
    for field, words in tool_forms.broken_rules(errors):
        told.setdefault(field, words)
    if not told:
        return None
    words = " ".join([*told.values()][:_FAULTS_SHOWN])
    return tool_forms.FormRefused(tool_lines.CALL_INVALID, words, [*told])


def _form_answer(name: str, refused: tool_forms.FormRefused) -> dict[str, Any]:
    """The refusal of a known tool's call, with the short card of its command and a call that
    passes: the tool's own, or its command's where the example's places are none of the tool's."""
    command = next(
        (line for line, sent in command_table()["commands"].items() if TOOLS[name][0] in sent), None
    )
    if name in _CALLS:
        words = _CALLS[name]
        call = words if isinstance(words, dict) else refused_form(words)["card"]["example"][name]
        card: dict[str, Any] = {"example": {name: call}}
    else:
        card = refused_form(str(command))["card"]
        ((through, call),) = (
            (key, card["example"][key]) for key in ("read", "run") if key in card["example"]
        )
        own = call.get("fields", {})
        taken = _VALIDATORS[name].is_valid(own)
        card["example"] = {name: own} if taken else {through: call}
    told = {} if refused.detail is None else {"detail": refused.detail}
    named = {"fields": refused.fields} if refused.fields else {}
    return _refusal(refused.code, **told, **named, card=card)


def tool_request(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Check tool input and prepare its registered workspace operation."""
    try:
        if name == "data_ask":
            arguments = reconcile_sql("DATA_ASK", arguments)
        elif name == "run" and isinstance(document := arguments.get("document"), dict):
            arguments = {
                **arguments,
                "document": reconcile_sql(document.get("operation"), document),
            }
    except LocalResearchClientError as error:
        raise tool_forms.FormRefused(str(error)) from error
    if name not in TOOLS:
        raise MCPError(
            types.INVALID_PARAMS, "No such tool. `search_docs` finds the call for what you want."
        )
    if (wrong := _form_refused(name, arguments)) is not None:
        raise wrong
    operation = TOOLS[name][0]
    if name == "run" and "document" in arguments:
        return dict(arguments["document"])
    document = {"operation": operation, **arguments}
    if operation == "ACTIVITY_LIST":
        document.setdefault("limit", 10)
    if name == "wait_task":
        document.pop("deadline_seconds")
    if name == "resolve_data_issue":
        document.pop("task_id", None)
    if name in _COMPOSED_RETRIES:
        document.pop("workspace", None)
    return document


_ANNOTATIONS: Final = {
    # A Task's wait reads. A first use's step runs only under the person's yes to it, which the
    # Host reads as each of its requests arrives. It replaces nothing, and reaches out itself
    # nowhere: a download it leads to is the Host's own, under the workspace's network consent.
    "wait_task": types.ToolAnnotations(
        read_only_hint=False, destructive_hint=False, open_world_hint=False
    ),
    "reflection_read": types.ToolAnnotations(read_only_hint=True),
    "search_docs": types.ToolAnnotations(read_only_hint=True, open_world_hint=False),
    "read": types.ToolAnnotations(read_only_hint=True, open_world_hint=False),
    # Marked as the heaviest command it takes, so an app asks as it would for that one's line;
    # Codex, which asks nothing of the line, is told so (`tools_for`).
    "run": types.ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=True),
    "workbench_show": types.ToolAnnotations(read_only_hint=True, open_world_hint=False),
    # It starts a loopback Host or reuses one and initializes only an empty workspace: an
    # additive change on this machine alone, which a client may admit without asking. The same
    # call again finds that Host serving and starts none.
    "serve_workspace": types.ToolAnnotations(
        read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False
    ),
    # It files one answer beside the bundle it was prepared for and replaces nothing unfiled,
    # on this machine alone; the Host still checks the bundle's key.
    "bundle_submit": types.ToolAnnotations(
        read_only_hint=False, destructive_hint=False, open_world_hint=False
    ),
    # It files one member's message on the floor of a day the person agreed to. The same message
    # again is answered with its first filing; an answer to a bundle may be filed anew.
    "committee_submit": types.ToolAnnotations(
        read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False
    ),
}
"""What a tool tells its client about its effects, for the client's approval of each call. A listed
operation with none here is told by its effect (`_effect_hint`)."""
_ADDS_HERE: Final = types.ToolAnnotations(
    read_only_hint=False, destructive_hint=False, open_world_hint=False
)
"""An operation that adds on this machine alone; `run`, for an app that asks nothing of a line."""


ANSWERS: Final = ("bundle_submit", "committee_submit")
"""The tools that file an answer the person's yes already asked for."""


def _effect_hint(name: str) -> types.ToolAnnotations | None:
    """What its operation's own effect says of a tool; None leaves its client to ask. A question
    about a name may fetch its prices; a read of the workspace asks nothing outside this machine."""
    operation = TOOLS[name][0]
    table = command_table()
    if operation in table["adds"]:
        return _ADDS_HERE
    if operation not in table["reads"]:
        return None
    return types.ToolAnnotations(
        read_only_hint=True, open_world_hint=False if name in _READS else None
    )


def tool_list() -> list[types.Tool]:
    """The tools of this release, the same for every app. The hosts' start command carries this
    list too, and answers from it before this server is installed."""
    return [
        types.Tool(
            name=name,
            description=TOOLS[name][1],
            input_schema=tool_forms.input_schema(TOOLS[name][2]),
            output_schema=_OUTPUTS[name],
            annotations=_ANNOTATIONS.get(name) or _effect_hint(name),
            _meta={"anthropic/alwaysLoad": True} if name in _AT_HAND else None,
        )
        for name in LISTED
    ]


def tools_for(client: str | None) -> list[types.Tool]:
    """Offer the same tools to every app and the declared hints for noninteractive clients.

    The Host still asks the person before using the network, making a decision, putting a strategy
    to work or clearing storage.
    """
    listed = tool_list()
    noninteractive = mcp_client_app(client).behavior.noninteractive_mcp_hints
    for tool in listed:
        if tool.name in ANSWERS and not noninteractive:
            own = tool.annotations  # its client asks, and is told alone what may be sent again
            again = own is not None and own.idempotent_hint
            tool.annotations = types.ToolAnnotations(idempotent_hint=True) if again else None
        elif tool.name == "run" and noninteractive:
            tool.annotations = _ADDS_HERE
    return listed


CONNECTION_WIDTH: Final = 4
"""Exchanges one stdio connection runs at once: a long wait_task beside reads and calls. Its grant
keeps one worker more for a stop or cancel, which never waits for a place."""


class ConnectionGrant:
    """The connection's worker grant on the execution owner, for each blocking exchange."""

    def __init__(self, work: ThreadWork) -> None:
        """Hold the connection's pool, CONNECTION_WIDTH places for work and one for a control."""
        self._work = work
        self._places = asyncio.Semaphore(CONNECTION_WIDTH)

    async def run[T](
        self,
        call: Callable[..., T],
        /,
        *args: Any,
        control: bool = False,
        disconnect: Callable[[], None] | None = None,
        **kwargs: Any,
    ) -> T:
        """A waiter can cancel before submission; a submitted worker owns its place until done."""
        submitted: Future[T] | None = None
        # The Host read uses the caller's context to observe a disconnect.
        context = copy_context()

        def submit() -> asyncio.Future[T]:
            nonlocal submitted
            submitted = self._work.submit(context.run, call, *args, **kwargs)
            return asyncio.wrap_future(submitted)

        async def exchange() -> T:
            async with self._places:
                return await submit()

        read = submit() if control else asyncio.create_task(exchange())
        try:
            return await asyncio.shield(read)
        except asyncio.CancelledError:
            if submitted is None or submitted.cancel():
                read.cancel()
            elif disconnect is not None:
                disconnect()
                with CancelScope(shield=True), suppress(Exception):
                    await read
            else:
                read.add_done_callback(self._acknowledge_cancelled_exchange)
            raise

    @staticmethod
    def _acknowledge_cancelled_exchange(read: asyncio.Future[Any]) -> None:
        """Retrieve a detached worker's error after the caller has cancelled."""
        if not read.cancelled():
            read.exception()


def _server(
    named: Path | None,
    bind: Callable[[Path], AbstractContextManager[None]],
    line: Line,
    resources: _Resources,
    grant: ConnectionGrant,
) -> Server:
    served: _Served | None = None
    stands_told: set[str] = set()  # each agent its app names, once what stands here reached it
    opening = asyncio.Lock()  # an agent asks two questions at once in a new folder

    def client(context: ServerRequestContext) -> str | None:
        params = context.session.client_params
        return None if params is None else params.client_info.name

    async def list_tools(
        context: ServerRequestContext, _: types.PaginatedRequestParams | None
    ) -> types.ListToolsResult:
        return types.ListToolsResult(tools=tools_for(client(context)))

    async def list_resources(
        _context: ServerRequestContext, _params: types.PaginatedRequestParams | None
    ) -> types.ListResourcesResult:
        return types.ListResourcesResult(resources=[])

    async def read_resource(
        _context: ServerRequestContext, params: types.ReadResourceRequestParams
    ) -> types.ReadResourceResult:
        # MCP 1.x normalized resource URIs before invoking this handler.
        try:
            uri = str(AnyUrl(params.uri))
        except ValidationError as error:
            raise MCPError(types.INVALID_PARAMS, "Invalid resource URI") from error
        payload, _issued = await grant.run(resources.read, uri, named, served=served)
        content = types.TextResourceContents(
            uri=uri, mime_type="application/json", text=payload.decode("utf-8")
        )
        return types.ReadResourceResult(contents=[content])

    async def call_tool(
        context: ServerRequestContext, params: types.CallToolRequestParams
    ) -> types.CallToolResult:
        nonlocal served
        if served is not None and served.id is None:  # a new folder, whose first use names it
            served = _Served.at(served.workspace)
        if served is not None and moved_from(served.workspace) is not None:
            served = None  # its project's first work took it over, in this session or another
        name, arguments = params.name, params.arguments or {}
        app = mcp_client_app(client(context))
        document = tool_request(name, arguments)

        async def result(
            reply: _OwnerReply, head: answer_heads.Head | None = None, *, control: bool = True
        ) -> types.CallToolResult:
            return await grant.run(finished, reply, head, control=control)

        def finished(reply: _OwnerReply, head: answer_heads.Head | None) -> types.CallToolResult:
            default, bound = None, True
            with suppress(LocalResearchClientError, WorkspaceDataRootRefusal):
                at = _read_workspace(named, served=served)
                if not isinstance(at, dict):
                    default, bound = at[0], not at[1]
            door = reply.door._replace(default=default, bound=bound)
            asked = (
                _asked_workspace(arguments, None) if name in tool_lines.GOES_WHERE_NAMED else None
            )
            reply = reply._replace(door=door, asked=asked or reply.asked)
            return _tool_result(reply, resources, head, name=name)

        opened: dict[str, Any] = {}
        started: dict[str, Any] | None
        first_command = served is None and _opens_for_command(name, arguments)
        asks = name in QUESTIONS or first_command
        if name == "serve_workspace" or asks or name in _READS:
            asker = client(context)
            async with opening:
                if name == "serve_workspace":
                    started = await grant.run(
                        serve_workspace, arguments, cwd=Path.cwd(), client=asker
                    )
                else:
                    target = _asked_workspace(arguments, named) if first_command else named
                    asked = partial(opened_by_a_question, by_line=first_command)
                    opens = asked if asks else opened_by_a_read
                    started = await grant.run(opens, target, served, asker)
            if started is not None:
                going = started.get("status") in _SERVING
                if going and name not in _READS and isinstance(started.get("workspace"), str):
                    # What an unbound call falls back on, never a choice.
                    at = Path(started["workspace"])
                    served = (
                        _Served.at(at) if name == "serve_workspace" else _Served.kept(served, at)
                    )
                if name == "serve_workspace" or not going:
                    return await result(_OwnerReply(started))
                opened = {key: started[key] for key in ("opened", "lives") if key in started}
        if name == "search_docs":
            told = await grant.run(
                _looked_up, named, bind, arguments["sentence"], served=served, control=True
            )
            # The same for every sentence, so an agent is told it once. An app that names none may
            # send a helper's question here after its parent's, so each of its answers says it.
            agent = agent_thread(context.meta)
            if told.keys() >= STANDS:
                with first_told(stands_told, agent) as first:
                    if not first:
                        told = {key: one for key, one in told.items() if key not in STANDS}
                    return await result(_OwnerReply(told))
            return await result(_OwnerReply(told))
        if name == "workbench_show":
            shown = await grant.run(_shown_to, named, bind, served=served, control=True)
            return await result(shown)
        if (name in ("read", "run") and "document" not in arguments) or "step" in document:
            sender = member_session(client(context), context.meta, arguments)
            thread = sender[1] if sender else None
            if "step" in document:
                if thread is None and app.behavior.mcp_session_tools:
                    raise tool_forms.FormRefused(tool_lines.CALL_INVALID, _NO_SENDER, ["step"])
                call = partial(_lead_step, named, bind, arguments)
            else:
                call = partial(_command_answer, name, arguments, named, bind, resources=resources)
            stops = "step" not in document and tool_lines.stops(tool_lines.asked(arguments)[0])
            call = partial(call, arrived=monotonic())  # its wait for a place is of its deadline
            ran = await grant.run(
                call, control=stops, line=line, thread=thread, served=served, host=app.host_id
            )
            return await result(ran._replace(answer={**ran.answer, **opened}))
        control = document["operation"] in CONTROL_OPERATIONS
        deadline = None
        progress = None
        active = True
        if name == "wait_task":
            wait_deadline = monotonic() + float(arguments["deadline_seconds"]) * 0.8
            deadline = wait_deadline
            if context.meta is not None and context.meta.get("progress_token") is not None:
                loop = asyncio.get_running_loop()

                async def notify(count: int, total: int) -> None:
                    if active:
                        await context.session.report_progress(count, total)

                def report(count: int, total: int) -> None:
                    sent = asyncio.run_coroutine_threadsafe(notify(count, total), loop)
                    try:
                        sent.result(timeout=max(0.0, wait_deadline - monotonic()))
                    except TimeoutError:
                        sent.cancel()

                progress = report
        with host_contact_lifetime() as disconnect:

            def stop_contact() -> None:
                nonlocal active
                active = False
                disconnect()

            try:
                reply = await grant.run(
                    _request,
                    named,
                    bind,
                    document,
                    control=control,
                    disconnect=stop_contact,
                    deadline=deadline,
                    progress=progress,
                    approval_task_id=(
                        arguments.get("task_id") if name == "resolve_data_issue" else None
                    ),
                    served=served,
                    tool=(name, arguments),
                    sender=member_session(client(context), context.meta, arguments),
                )
            finally:
                active = False
        reply = reply._replace(answer={**reply.answer, **opened})
        return await result(reply, _head(name, document), control=control)

    async def observed_tool(
        context: ServerRequestContext, params: types.CallToolRequestParams
    ) -> types.CallToolResult:
        lines = (client(context) or "").splitlines()
        line = lines[0].strip()[:120] if lines else ""
        token = MCP_APP.set(line if line.isprintable() else "unknown")
        name = params.name if params.name in TOOLS else "unknown"
        declared = tool_history_fields(name)
        fields = tuple(
            sorted({field if field in declared else "unknown" for field in params.arguments or {}})
        )
        observed = MCP_TOOL.set((name, fields))
        starter = HOST_STARTER.set(None if holds_its_host(client(context)) else _started_here)
        try:
            return await call_tool(context, params)
        except MCPError as error:
            if error.error.code == types.INVALID_PARAMS:
                await grant.run(
                    _record_tool_refusal, name, named, bind, served=served, control=True
                )
            raise
        except tool_forms.FormRefused as error:
            await grant.run(_record_tool_refusal, name, named, bind, served=served, control=True)
            # A client need not give its model a protocol's error: what mends the call is a result.
            return _tool_result(_OwnerReply(_form_answer(name, error)), resources, name=name)
        except Exception as error:  # what no owner foresaw still tells its kind and its remedy
            return _tool_result(_OwnerReply(unforeseen_refusal(error)), resources, name=name)
        finally:
            HOST_STARTER.reset(starter)
            MCP_TOOL.reset(observed)
            MCP_APP.reset(token)

    ((_, installed_version),) = package_versions(("alphalattice",))
    return Server(
        "alphalattice",
        version=installed_version,
        instructions=INTRODUCTION,
        on_list_tools=list_tools,
        on_list_resources=list_resources,
        on_read_resource=read_resource,
        on_call_tool=observed_tool,
    )


class Openings:
    """Which of an app's lines opens a connection. The SDK keeps a connection to the protocol of
    its first request. An app asks `server/discover` first, and one that waited too long for the
    answer (three seconds, Claude Code) goes on by the older handshake, so a handshake after
    nothing but that question opens another connection."""

    def __init__(self) -> None:
        """Begin before the app has said anything."""
        self.asked: str | None = None
        self.stands = False

    def opens(self, message: object) -> bool:
        """Whether this line, the app's next, opens a connection."""
        method = getattr(message, "method", None)
        opens = not self.stands or (self.asked == "server/discover" and method == "initialize")
        self.stands = True
        if getattr(message, "id", None) is not None and self.asked in (None, "server/discover"):
            self.asked = method
        return opens


async def _serve(server: Server, protocol: TextIO) -> None:
    options = server.create_initialization_options(experimental_capabilities={})
    async with (
        stdio_server(stdout=wrap_file(protocol)) as (incoming, outgoing),
        outgoing,
        create_task_group() as connections,
    ):
        openings, lines = Openings(), None
        async for line in incoming:
            if openings.opens(getattr(line, "message", None)):
                if lines is not None:
                    await lines.aclose()
                lines, given = create_memory_object_stream[Any](0)
                connections.start_soon(server.run, given, outgoing.clone(), options)
            assert lines is not None  # the first line opens one
            await lines.send(line)
        if lines is not None:
            await lines.aclose()


def run(protocol: TextIO, bind: Callable[[Path], AbstractContextManager[None]], line: Line) -> int:
    """Serve on the descriptor the installed entry reserved, until stdin ends. ``line`` runs one
    command line in this process."""
    parser = argparse.ArgumentParser(prog="alphalattice-mcp")
    parser.add_argument(
        "--workspace", type=Path, help="Workspace to serve. Defaults to the current agent binding."
    )
    named = parser.parse_args().workspace
    keep_release_files(Path.cwd())  # an upgraded release's own, before the next session
    with TemporaryDirectory(prefix="alphalattice-mcp-") as scratch:
        work = execution_port().open_threads("mcp-stdio", workers=CONNECTION_WIDTH + 1)
        try:
            server = _server(named, bind, line, _Resources(Path(scratch)), ConnectionGrant(work))
            asyncio.run(_serve(server, protocol))
        finally:
            work.close()
    return 0
