"""Model-oriented workspace tools through the registered Host operations."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from collections.abc import Callable, Mapping
from concurrent.futures import Future
from contextlib import AbstractContextManager, suppress
from contextvars import copy_context
from importlib import import_module
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from time import monotonic
from typing import Any, Final, NamedTuple, Protocol, TextIO, cast
from uuid import uuid4

from anyio import CancelScope, wrap_file
from mcp import MCPError, types
from mcp.server import Server, ServerRequestContext
from mcp.server.stdio import stdio_server
from pydantic import AnyUrl, ValidationError

from alphalattice.capabilities.domain_contracts.environment import package_versions
from alphalattice.capabilities.domain_contracts.project_layout import (
    WorkspaceDataRootRefusal,
    held_serve_data_root,
    keep_release_files,
    recorded_data_root,
    recorded_research_workspace,
    resolve_workspace_data_root,
    restored_and_unopened,
    workspace_in_project,
)
from alphalattice.kernel.execution import ThreadWork, execution_port

from . import answer_heads, call_span, cli_invocation
from .cli import _workspace, needs, workspace_data_root_refusal
from .cli import main as run_command
from .cli_contract import (
    CONTROL_OPERATIONS,
    MCP_APP,
    MCP_TOOL,
    READ_OPERATIONS,
    client_failure,
    client_refusal,
    command,
    command_table,
    entry,
    error_projection,
    operation_schema,
    refusal_code,
    refusal_words,
    worded,
)
from .cli_profile import SENTENCE_CHARACTERS
from .client import (
    COMPACT_UUID_REFERENCE,
    PAGE_REFUSED,
    LocalResearchClient,
    _bundle_directory,
    attached,
    compact_display,
    delivery_record,
    pages_apart,
    report_page,
    saved_answer_bytes,
    saved_answer_json,
    whole_references,
)
from .failure_codes import LocalResearchClientError, client_recovery_fields, host_contact_error
from .host_lookup import workspace_absence_recovery
from .lead_steps import STEP_SCHEMA, take
from .operations import tool_name
from .portfolio_research import request_document_schema
from .thin_cli import (
    DEFAULT_HTTP_WAIT_SECONDS,
    FIRST_USE_NOTICE,
    HostStartOutcome,
    HostStartRefusal,
    caller_settings,
    host_contact_lifetime,
    one_command,
    serve_held,
    workspace_connection_key,
)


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
    "maximum": 540,
    "description": "The caller's remaining tool deadline in seconds. The wait returns before it.",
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
            "description": "The research workspace folder inside the folder the agent opened: "
            "absolute, or relative to it. A new folder is initialized without preparing data; "
            "this server chooses its data root as the CLI does. Omit it once the project's first "
            "use has completed: this server serves the research workspace it recorded then.",
        },
        "port": {
            "type": "integer",
            "minimum": 0,
            "maximum": 65535,
            "description": "Only as a refused start's mcp_tool arguments name it.",
        },
        "resident": {
            "type": "boolean",
            "description": "Only as a refused start's mcp_tool arguments name it.",
        },
        "no_resident": {
            "type": "boolean",
            "description": "Only as a refused start's mcp_tool arguments name it; never with "
            "resident.",
        },
    },
    "additionalProperties": False,
}
_LOOKUP_SCHEMA: dict[str, Any] = {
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
for _tool_schema in (_WAIT_SCHEMA, _STEP_WAIT_SCHEMA, _ISSUE_SCHEMA):
    _tool_schema["properties"]["workspace"] = {
        "type": "string",
        "minLength": 1,
        "maxLength": 4096,
        "description": "The exact workspace named by the server's corrected retry, if given.",
    }
_COMPOSED_RETRIES = frozenset({"wait_task", "resolve_data_issue"})
_SUMMARY_BYTES = 8 * 1024
_SUMMARY: Final = "alphalattice.mcp-result-summary.v1"
_RESOURCE_BYTES: Final = 160
"""What the address of a saved answer's resource takes of a head's print."""
_SUMMARY_FIELDS: Final = (
    "status",
    "failure_code",
    "refused",
    "next_action",
    "workspace_id",
    "caller",
    "task_id",
    "goal_id",
    "lifecycle",
    "receipt_hash",
    "case_token",
    "report_page",
)
"""What a result too long to print whole keeps at its top, beside its `summary`."""
_RESOURCE_SLOTS = 8
_RESOURCE_NOT_FOUND = -32002


def _journey() -> dict[str, tuple[str, str, dict[str, Any]]]:
    """Each operation of the registry's journey as a tool named by its command, with the
    command's purpose and the request's own fields, the required ones required."""
    table = command_table()
    named = {op: line for line, ops in table["commands"].items() for op in ops}
    tools: dict[str, tuple[str, str, dict[str, Any]]] = {}
    for operation in table["journey"]:
        contract = table["fields"][operation]
        schema = _schema(
            tuple(contract["allowed"]),
            required=frozenset(contract["required"]),
            operation=operation,
        )
        tools[tool_name(named[operation])] = (operation, table["purposes"][operation], schema)
    return tools


TOOLS = {
    **_journey(),
    "lookup": (
        "LOOKUP",
        "Say in a sentence, in any words, what you want to do or know, or paste a refusal: the "
        "nearest commands, way out or knowledge, and where another question goes. Ask it first "
        "when an answer offers no next step.",
        _LOOKUP_SCHEMA,
    ),
    "workbench_show": (
        "WORKBENCH_SHOW",
        "What the person has open in the Workbench. Read it first when they say it, this or these "
        "two and name nothing.",
        {"type": "object", "properties": {}, "additionalProperties": False},
    ),
    "wait_task": (
        "STATUS",
        "Wait within the caller's tool deadline and read the Task's latest state.",
        _STEP_WAIT_SCHEMA,
    ),
    "resolve_data_issue": (
        "DATA_ISSUE_CONFIRM",
        "Apply an exact data-issue choice under a person's grant, or ask for that grant.",
        _ISSUE_SCHEMA,
    ),
    "serve_workspace": (
        "SERVE",
        "Start or reuse the workspace's Host from this server, outside the agent's sandbox, "
        "and return its launch line or its refusal. The Host ends with this agent session.",
        _SERVE_SCHEMA,
    ),
}
"""The journey's tools, and five composed ones: the product asked in a sentence, what the person
has open, a bounded wait on a Task's status, a data-issue choice that asks for the person's
grant when it needs one, and the Host's start from this server, which its agent runs outside
the turn's sandbox (`serve_held`)."""


class _ArgumentsValidator(Protocol):
    def is_valid(self, instance: object, /) -> bool: ...


class _ValidatorFactory(Protocol):
    FORMAT_CHECKER: object

    def __call__(
        self, schema: dict[str, Any], *, format_checker: object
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
    can_serve: bool = False,
    recorded_read: bool = False,
) -> dict[str, Any]:
    code = str(error)
    # A later session finds the workspace the project recorded and no Host: it ended with the
    # session that started it. Where this server can start one, its own tool is the way on.
    ended = can_serve and recorded_read and code == "local_client.service_not_running"
    if ended or (code == _UNBOUND and document["operation"] in READ_OPERATIONS):
        return {
            "status": "REFUSED",
            "failure_code": code,
            "next_action": "SERVE_THE_WORKSPACE",
            "detail": worded(
                "local_client.mcp_workspace_serve"
                if can_serve
                else "local_client.mcp_workspace_open"
            ),
            **(
                {
                    "next_requests": {
                        "serve": {
                            "mcp_tool": {
                                "server": "alphalattice",
                                "name": "serve_workspace",
                                "arguments": {"workspace": str(workspace)} if ended else {},
                            }
                        }
                    }
                }
                if can_serve
                else {}
            ),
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


class _OwnerReply(NamedTuple):
    """The owner's projection, its original bytes and the authenticated workspace scope."""

    answer: dict[str, Any]
    raw: bytes | None = None
    workspace_key: str | None = None
    whole: bytes | None = None
    """A step's whole answer, beside the bounded one its command printed."""


def _read_workspace(
    named: Path | None, directory: Path | None = None, *, served: Path | None = None
) -> tuple[Path, bool] | dict[str, Any]:
    """Resolve a read as the CLI does, or read the server or project's own workspace record."""
    try:
        return _workspace(named, directory)[0], False
    except LocalResearchClientError as error:
        if str(error) != _UNBOUND:
            raise
        if served is not None:
            return served, True
        recorded = _recorded_workspace(Path.cwd())
        if recorded is None:
            raise
        if isinstance(recorded, dict):
            return recorded
        return _workspace(recorded, directory)[0], True


def _lead_step(
    named: Path | None,
    bind: Callable[[Path], AbstractContextManager[None]],
    arguments: dict[str, Any],
    *,
    thread: str,
    served: Path | None,
) -> _OwnerReply:
    """Run a first use's next step in this server as the calling session's own command."""

    def refuse_serve(_arguments: list[str]) -> int:
        raise ValueError("a lead's step starts no Host")

    document = {"operation": "GOAL_SHOW"}
    workspace: Path | None = None
    whole: list[bytes] = []
    with one_command():
        try:
            selected = _read_workspace(named, served=served)
            if isinstance(selected, dict):
                return _OwnerReply(selected)
            workspace, _ = selected
            with bind(workspace):
                answer = take(
                    arguments["step"],
                    workspace,
                    thread,
                    float(arguments["deadline_seconds"]) * 0.8,
                    caller_settings(),
                    read=LocalResearchClient(workspace, require_current_build=True).request,
                    run=lambda line: run_command(line, serve=refuse_serve),
                    whole=whole,
                )
                key = workspace_connection_key(workspace)
                return _OwnerReply(answer, workspace_key=key, whole=whole[0] if whole else None)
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
    served: Path | None = None,
    tool: tuple[str, dict[str, Any]] | None = None,
    can_serve: bool = False,
    sender: tuple[str, str] | None = None,
) -> _OwnerReply:
    """Open this invocation's Host contact and send its operation or bounded status reads.

    `served` is the workspace this server's own `serve_workspace` started or reused. A bounded
    wait whose Session has no binding at all waits there: a Codex turn's sandbox keeps its
    Session from binding, and the 12-14 Luna lead's `wait_task` was refused unbound on both days
    and polled a CLI wait instead. An unbound read uses the workspace this server served
    or the one the project recorded, without starting a Host."""
    workspace: Path | None = None
    recorded_read = False
    retry = tool[1].get("workspace") if tool is not None and tool[0] in _COMPOSED_RETRIES else None
    with one_command():
        try:
            # A specialist's submit is routed by its bundle, as the CLI routes it: the bundle's
            # workspace when no binding names one, and a binding that names another is refused.
            directory = _bundle_directory(document)
            try:
                if document["operation"] in READ_OPERATIONS or deadline is not None:
                    selected = _read_workspace(named, directory, served=served)
                    if isinstance(selected, dict):
                        return _OwnerReply(selected)
                    workspace, recorded_read = selected
                else:
                    workspace = _workspace(named, directory)[0]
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
                        if unwritten:  # the owner's outcome stands, its page's failure beside it
                            refusal = client_refusal(PAGE_REFUSED)
                            answer["local_failure"] = {
                                "failure_code": PAGE_REFUSED,
                                "detail": refusal.detail,
                                "next_action": refusal.next_action,
                            }
                return _OwnerReply(answer, raw, workspace_connection_key(workspace))
        except HostStartRefusal as error:
            if error.contact is None:
                return _OwnerReply(error.answer)
            return _OwnerReply(
                _local_refusal(host_contact_error(error.contact), document, workspace)
            )
        except WorkspaceDataRootRefusal as error:
            return _OwnerReply(workspace_data_root_refusal(error))
        except LocalResearchClientError as error:
            return _OwnerReply(
                _local_refusal(
                    error,
                    document,
                    workspace,
                    tool,
                    can_serve=can_serve,
                    recorded_read=recorded_read,
                )
            )


class _SavedResource(NamedTuple):
    """One issued answer's owner scope, file and exact byte identity."""

    workspace_key: str
    path: Path
    size: int
    digest: str


def _resource_refusal(code: str) -> MCPError:
    """Report an unreadable or unauthorized resource with its exact reason."""
    return MCPError(_RESOURCE_NOT_FOUND, code)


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
        uri = f"alphalattice://answers/{key}"
        path = self.root / f"{key}.json"
        payload = reply.whole or saved_answer_json(reply.answer)
        digest = write_sealed_file(path, payload)
        resource = _SavedResource(reply.workspace_key, path, len(payload), digest)
        with self.lock:
            self.issued[uri] = resource
            if len(self.issued) > _RESOURCE_SLOTS:
                self.issued.pop(next(iter(self.issued))).path.unlink(missing_ok=True)
        return uri

    def read(self, uri: str, named: Path | None, *, served: Path | None = None) -> bytes:
        """Read an issued snapshot through the saved-answer owner in its original scope."""
        try:
            selected = _read_workspace(named, served=served)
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
                return saved_answer_bytes(resource.path, size=resource.size, digest=resource.digest)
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
    reply: _OwnerReply, resources: _Resources, head: answer_heads.Head | None = None
) -> types.CallToolResult:
    answer = delivery_record(reply.answer)
    if reply.whole is not None:
        answer = {**answer, "resource_uri": resources.save(reply)}
    code = refusal_code(answer)
    if code:
        words = refusal_words(code)
        answer = {**words, **error_projection(answer), **answer, "failure_code": code}
    if head and reply.raw is not None:
        top: dict[str, Any] = {
            key: answer[key] for key in (*_SUMMARY_FIELDS, "next_requests") if key in answer
        }
        drawn = answer_heads.draw(
            {**top, "representation": _SUMMARY, "data": answer},
            head,
            room=answer_heads.PRINT_BYTES - _RESOURCE_BYTES,
        )
        answer = {"summary" if key == "data" else key: part for key, part in drawn.items()}
        if drawn["omitted_sections"]:
            answer["resource_uri"] = resources.save(reply)
    rendered = json.dumps(answer, ensure_ascii=False)
    if not head and reply.raw is not None and len(rendered.encode("utf-8")) > _SUMMARY_BYTES:
        uri = resources.save(reply)
        summary: dict[str, Any] = {
            **{key: answer[key] for key in _SUMMARY_FIELDS if key in answer},
            "representation": _SUMMARY,
            "resource_uri": uri,
        }
        compact = compact_display(answer, budget=_SUMMARY_BYTES - 1024)
        answer = {**summary, "summary": compact["data"]}
        rendered = json.dumps(answer, ensure_ascii=False)
        if len(rendered.encode("utf-8")) > _SUMMARY_BYTES:
            answer = summary
            rendered = json.dumps(answer, ensure_ascii=False)
    return types.CallToolResult(
        is_error=code is not None,
        structured_content=answer,
        content=[types.TextContent(type="text", text=rendered)],
    )


_INSTALLATION: Final = Path(__file__).resolve().parents[2]
"""This server's installation: the alphalattice package's folder, whose code a held start runs."""


def serve_target(
    arguments: dict[str, Any], *, cwd: Path, installation: Path = _INSTALLATION
) -> tuple[Path, Path | None] | dict[str, Any]:
    """The workspace `serve_workspace` starts and the data root it gives a new one, or the
    refusal: the agent names only a workspace, inside the folder it opened (``cwd``), or none or
    that folder itself, which its launch reads as that project's own first use when no record
    names it; the root is the workspace's recorded one, refused when missing, or for a new
    workspace the one the data-root owner gives it (`held_serve_data_root`).

    An ``installation`` inside the opened folder is refused first: the turn can write that
    code, and the held start would run it with the person's own token."""
    project = cwd.resolve()
    if installation.resolve().is_relative_to(project):
        words = refusal_words(INSTALLATION_INSIDE_PROJECT)
        return {
            "status": "REFUSED",
            "failure_code": INSTALLATION_INSIDE_PROJECT,
            "installation": str(installation),
            **words,
            "detail": str(words["detail"]).format(installation=installation, project=project),
        }
    workspace = (project / arguments.get("workspace", "")).resolve()
    if workspace == project:
        recorded = _recorded_workspace(project)
        if isinstance(recorded, dict):
            return recorded
        if recorded is None:  # its launch takes the project's own first use, or refuses
            return project, None
        workspace = recorded
    if not workspace_in_project(workspace, project):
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
        return workspace, held_serve_data_root(workspace, project)
    except WorkspaceDataRootRefusal as error:
        return workspace_data_root_refusal(error)


def _recorded_workspace(project: Path) -> Path | dict[str, Any] | None:
    """The research workspace the project recorded when its first use opened, None where it
    recorded none, or the refusal of a record this product cannot read."""
    try:
        return recorded_research_workspace(project)
    except ValueError as error:
        code = str(error)
    words = refusal_words(code)
    return {
        "status": "REFUSED",
        "failure_code": code,
        **words,
        "detail": str(words["detail"]).format(project=project),
    }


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
    if status == _STARTED:
        return {
            "status": "STARTED",
            "workspace": str(workspace),
            "lines": lines,
            "next_action": "OPEN_THE_WORKBENCH",
            "detail": str(worded("host.open_the_workbench")),
        }
    return {
        "status": "REFUSED",
        "failure_code": "local_web.service_not_started",
        "workspace": str(workspace),
        "lines": lines,
        "next_action": "READ_THE_HOST_LOG",
    }


def serve_workspace(arguments: dict[str, Any], *, cwd: Path) -> dict[str, Any]:
    """Start or reuse the named workspace's Host as this server's own (`serve_target`) and
    answer with what its launch printed (`served_answer`). The serve's own checks, the daily
    road among them, are the CLI's."""
    target = serve_target(arguments, cwd=cwd)
    if isinstance(target, dict):
        return target
    workspace, root = target
    status, printed = serve_held(
        workspace,
        root,
        port=arguments.get("port", 0),
        resident=arguments.get("resident", False),
        no_resident=arguments.get("no_resident", False),
    )
    answer = served_answer(workspace, status, printed)
    project = cwd.resolve()
    if answer["status"] != "STARTED" or FIRST_USE_NOTICE in answer or _recorded_workspace(project):
        return answer
    from .goals import first_use_begins  # lazy: a project's first start

    begins = first_use_begins(project, workspace, host="codex")  # its one client
    return {**answer, **begins, "detail": f"{begins['detail']} {answer['detail']}"}


_STARTED: Final = int(HostStartOutcome.READY)
_SERVING: Final = frozenset({"STARTED", "ALREADY_SERVING"})
_UNBOUND: Final = "local_client.workspace_unbound"


WORKSPACE_OUTSIDE_PROJECT: Final = "local_client.workspace_outside_project"
"""A start named a workspace outside the folder its agent opened."""
INSTALLATION_INSIDE_PROJECT: Final = "local_client.installation_inside_project"
"""A held start whose own installation lies inside the folder its agent opened."""


def serves_from_here(client: str | None) -> bool:
    """Whether this server offers `serve_workspace`: on Windows, to a Codex client, whose turns
    run in a sandbox the Host must not share. Elsewhere a turn starts the Host itself."""
    return os.name == "nt" and client is not None and client.lower().startswith("codex")


def member_session(
    client: str | None, metadata: Mapping[str, Any] | None, arguments: Mapping[str, Any]
) -> tuple[str, str] | None:
    """The session a keyed call or a lead's step comes from: Codex starts one server for a session
    and its agents, whose environment names none of them, and gives the thread with each call."""
    thread = (metadata or {}).get("threadId")
    if not {"committee_key", "step"} & arguments.keys() or not isinstance(thread, str):
        return None
    return ("codex", thread) if (client or "").lower().startswith("codex") else None


def _looked_up(
    named: Path | None,
    bind: Callable[[Path], AbstractContextManager[None]],
    sentence: str,
    *,
    served: Path | None,
) -> dict[str, Any]:
    """The product's own answer to a sentence, made in this process; the workspace this
    connection reads, where it has one that opens, adds its lessons."""
    from alphalattice.interface.local_application import lookup  # lazy: the first question

    with suppress(LocalResearchClientError, WorkspaceDataRootRefusal):
        at = _read_workspace(named, served=served)
        if not isinstance(at, dict):
            with bind(at[0]):
                return lookup.answer(sentence, needs, workspace=at[0])
    return lookup.answer(sentence, needs)


def _shown_to(
    named: Path | None,
    bind: Callable[[Path], AbstractContextManager[None]],
    *,
    served: Path | None,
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
    served: Path | None,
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


def tool_request(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Check tool input and prepare its registered workspace operation."""
    validator = _VALIDATORS.get(name)
    if (
        validator is None
        or not validator.is_valid(arguments)
        or type(arguments.get("limit", 1)) is not int
        or (name == "wait_task" and not isfinite(arguments["deadline_seconds"]))
        or (name == "wait_task" and ("task_id" in arguments) == ("step" in arguments))
        or (
            name == "serve_workspace" and arguments.get("resident") and arguments.get("no_resident")
        )
    ):
        raise MCPError(types.INVALID_PARAMS, "Unknown tool or invalid arguments")
    operation = TOOLS[name][0]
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
    "lookup": types.ToolAnnotations(read_only_hint=True, open_world_hint=False),
    "workbench_show": types.ToolAnnotations(read_only_hint=True, open_world_hint=False),
    # It starts a loopback Host or reuses one and initializes only an empty workspace: an
    # additive change on this machine alone, which a client may admit without asking.
    "serve_workspace": types.ToolAnnotations(
        read_only_hint=False, destructive_hint=False, open_world_hint=False
    ),
    # It files one answer beside the bundle it was prepared for and replaces nothing unfiled,
    # on this machine alone; the Host still checks the bundle's key.
    "bundle_submit": types.ToolAnnotations(
        read_only_hint=False, destructive_hint=False, open_world_hint=False
    ),
}
"""What a tool tells its client about its effects, for the client's approval of each call."""


def tool_list() -> list[types.Tool]:
    """Every tool of this release, as Codex on Windows reads it. The hosts' start command carries
    this list too, and answers from it before this server is installed."""
    return [
        types.Tool(
            name=name,
            description=description,
            input_schema=schema,
            annotations=_ANNOTATIONS.get(name),
        )
        for name, (_, description, schema) in TOOLS.items()
    ]


def tools_for(client: str | None) -> list[types.Tool]:
    """The tools a client is offered: the start to Codex on Windows alone, and to Codex alone the
    hint that admits a review's answer unasked and a first use's steps, which it is offered."""
    codex, serves = (client or "").lower().startswith("codex"), serves_from_here(client)
    listed = [tool for tool in tool_list() if tool.name != "serve_workspace" or serves]
    for tool in listed:
        if tool.name == "bundle_submit" and not codex:
            tool.annotations = None
        if tool.name == "wait_task" and not codex:
            tool.input_schema = _WAIT_SCHEMA
            tool.annotations = types.ToolAnnotations(read_only_hint=True)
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
    resources: _Resources,
    grant: ConnectionGrant,
) -> Server:
    served: Path | None = None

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
        payload = await grant.run(resources.read, uri, named, served=served)
        content = types.TextResourceContents(
            uri=uri, mime_type="application/json", text=payload.decode("utf-8")
        )
        return types.ReadResourceResult(contents=[content])

    async def call_tool(
        context: ServerRequestContext, params: types.CallToolRequestParams
    ) -> types.CallToolResult:
        nonlocal served
        name, arguments = params.name, params.arguments or {}
        can_serve = serves_from_here(client(context))
        document = tool_request(name if name != "serve_workspace" or can_serve else "", arguments)
        if name == "serve_workspace":
            answer = await grant.run(serve_workspace, arguments, cwd=Path.cwd())
            if answer.get("status") in _SERVING and isinstance(answer.get("workspace"), str):
                served = Path(answer["workspace"])  # the unbound wait's fallback, never a choice
            return await grant.run(_tool_result, _OwnerReply(answer), resources, control=True)
        if name == "lookup":
            told = await grant.run(
                _looked_up, named, bind, arguments["sentence"], served=served, control=True
            )
            return await grant.run(_tool_result, _OwnerReply(told), resources, control=True)
        if name == "workbench_show":
            shown = await grant.run(_shown_to, named, bind, served=served, control=True)
            return await grant.run(_tool_result, shown, resources, control=True)
        if "step" in document:
            if not (codex := member_session(client(context), context.meta, arguments)):
                raise MCPError(types.INVALID_PARAMS, "Unknown tool or invalid arguments")
            stepped = await grant.run(
                _lead_step,
                named,
                bind,
                arguments,
                thread=codex[1],
                served=served,
            )
            return await grant.run(_tool_result, stepped, resources, control=True)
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
        try:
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
                        can_serve=can_serve,
                        sender=member_session(client(context), context.meta, arguments),
                    )
                finally:
                    active = False
            head = _head(name, document)
            return await grant.run(_tool_result, reply, resources, head, control=control)
        except Exception as error:
            raise MCPError(types.INTERNAL_ERROR, "Unable to read the workspace") from error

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
        try:
            return await call_tool(context, params)
        except MCPError as error:
            if error.error.code == types.INVALID_PARAMS:
                await grant.run(
                    _record_tool_refusal, name, named, bind, served=served, control=True
                )
            raise
        finally:
            MCP_TOOL.reset(observed)
            MCP_APP.reset(token)

    ((_, installed_version),) = package_versions(("alphalattice",))
    return Server(
        "alphalattice",
        version=installed_version,
        on_list_tools=list_tools,
        on_list_resources=list_resources,
        on_read_resource=read_resource,
        on_call_tool=observed_tool,
    )


async def _serve(server: Server, protocol: TextIO) -> None:
    async with stdio_server(stdout=wrap_file(protocol)) as (incoming, outgoing):
        options = server.create_initialization_options(experimental_capabilities={})
        await server.run(incoming, outgoing, options)


def run(protocol: TextIO, bind: Callable[[Path], AbstractContextManager[None]]) -> int:
    """Serve on the descriptor the installed entry reserved, until stdin ends."""
    parser = argparse.ArgumentParser(prog="alphalattice-mcp")
    parser.add_argument(
        "--workspace", type=Path, help="Workspace to serve. Defaults to the current agent binding."
    )
    named = parser.parse_args().workspace
    keep_release_files(Path.cwd())  # an upgraded release's own, before the next session
    with TemporaryDirectory(prefix="alphalattice-mcp-") as scratch:
        work = execution_port().open_threads("mcp-stdio", workers=CONNECTION_WIDTH + 1)
        try:
            server = _server(named, bind, _Resources(Path(scratch)), ConnectionGrant(work))
            asyncio.run(_serve(server, protocol))
        finally:
            work.close()
    return 0
