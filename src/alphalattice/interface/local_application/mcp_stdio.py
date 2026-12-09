"""Model-oriented workspace tools through the registered Host operations."""

from __future__ import annotations

import argparse
import asyncio
import json
from collections.abc import Callable
from contextlib import AbstractContextManager, suppress
from importlib import import_module
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from time import monotonic
from typing import Any, NamedTuple, Protocol, TextIO, cast
from uuid import uuid4

from anyio import CancelScope, wrap_file
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.shared.exceptions import McpError

from alphalattice.capabilities.domain_contracts.environment import package_versions
from alphalattice.capabilities.domain_contracts.project_layout import WorkspaceDataRootRefusal
from alphalattice.control.workspace_runtime.verified_facts import write_sealed_file

from .cli import _workspace, workspace_data_root_refusal
from .cli_contract import (
    client_failure,
    command,
    command_table,
    entry,
    error_projection,
    operation_schema,
    refusal_code,
    refusal_words,
    worded,
)
from .client import (
    COMPACT_UUID_REFERENCE,
    LocalResearchClient,
    _bundle_directory,
    attached,
    compact_display,
    saved_answer_bytes,
    saved_answer_json,
    whole_references,
)
from .failure_codes import LocalResearchClientError, client_recovery_fields, host_contact_error
from .operations import tool_name
from .portfolio_research import request_document_schema
from .thin_cli import (
    DEFAULT_HTTP_WAIT_SECONDS,
    HostStartRefusal,
    host_contact_lifetime,
    one_command,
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
    "maximum": DEFAULT_HTTP_WAIT_SECONDS,
    "description": "The caller's remaining tool deadline in seconds. The wait returns before it.",
}
_WAIT_SCHEMA["required"].append("deadline_seconds")
_WAITING_LIFECYCLES = frozenset({"QUEUED", "RUNNING", "DEFERRED", "CANCEL_REQUESTED"})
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
_SUMMARY_BYTES = 8 * 1024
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
    "wait_task": (
        "STATUS",
        "Wait within the caller's tool deadline and read the Task's latest state.",
        _WAIT_SCHEMA,
    ),
    "resolve_data_issue": (
        "DATA_ISSUE_CONFIRM",
        "Apply an exact data-issue choice under a person's grant, or ask for that grant.",
        _ISSUE_SCHEMA,
    ),
}
"""The journey's tools, and two that each send more than one request: a bounded wait on a
Task's status, and a data-issue choice that asks for the person's grant when it needs one."""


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
    error: LocalResearchClientError, document: dict[str, Any], workspace: Path | None
) -> dict[str, Any]:
    code = str(error)
    timeout = error.transport_timeout
    refusal, facts = client_failure(
        code,
        error.transport_request or document,
        error.__cause__,
        DEFAULT_HTTP_WAIT_SECONDS if timeout is None else timeout,
        False,
        workspace,
    )
    return {
        "status": "REFUSED",
        "failure_code": code,
        "detail": worded(refusal.detail),
        "next_action": refusal.next_action,
        **client_recovery_fields(error),
        **({"next_commands": error.next_commands} if error.next_commands is not None else {}),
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
    answer, raw = client.exchange(document, timeout=deadline - began)
    verified = answer.get("verified_stage_count", 0)
    lifecycle = answer.get("lifecycle")
    reported = False
    while lifecycle in _WAITING_LIFECYCLES and (now := monotonic()) < wait_until:
        answer, raw = client.exchange(
            {**document, "wait_seconds": min(20.0, wait_until - now)},
            timeout=deadline - now,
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


def _request(
    named: Path | None,
    bind: Callable[[Path], AbstractContextManager[None]],
    document: dict[str, Any],
    *,
    deadline: float | None = None,
    progress: Callable[[int, int], None] | None = None,
    approval_task_id: str | None = None,
) -> _OwnerReply:
    """Open this invocation's Host contact and send its operation or bounded status reads."""
    workspace: Path | None = None
    with one_command():
        try:
            # A specialist's submit is routed by its bundle, as the CLI routes it: the bundle's
            # workspace when no binding names one, and a binding that names another is refused.
            workspace, _, _ = _workspace(named, _bundle_directory(document))
            raw: bytes | None
            with bind(workspace):
                if deadline is not None:
                    # A bounded observation uses the current endpoint. The attaching tools
                    # have the launcher's own readiness allowance.
                    answer, raw = _wait_task(
                        LocalResearchClient(
                            workspace,
                            timeout=max(0.0, deadline - monotonic()),
                            require_current_build=True,
                        ),
                        document,
                        deadline,
                        progress,
                    )
                else:
                    client = attached(workspace)
                    if approval_task_id is not None:
                        answer, raw = _issue_result(client, document, approval_task_id)
                    else:
                        answer, raw = client.exchange(document)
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
            return _OwnerReply(_local_refusal(error, document, workspace))


class _SavedResource(NamedTuple):
    """One issued answer's owner scope, file and exact byte identity."""

    workspace_key: str
    path: Path
    size: int
    digest: str


def _resource_refusal(code: str) -> McpError:
    """Report an unreadable or unauthorized resource with its exact reason."""
    return McpError(types.ErrorData(code=_RESOURCE_NOT_FOUND, message=code))


class _Resources:
    """Keep a bounded set of immutable saved answers for this stdio session."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.issued: dict[str, _SavedResource] = {}
        self.lock = Lock()

    def save(self, reply: _OwnerReply) -> str:
        """Issue an opaque URI for the exact bytes the CLI would save."""
        assert reply.raw is not None and reply.workspace_key is not None
        key = str(uuid4())
        uri = f"alphalattice://answers/{key}"
        path = self.root / f"{key}.json"
        payload = saved_answer_json(reply.answer, reply.raw)
        digest = write_sealed_file(path, payload)
        resource = _SavedResource(reply.workspace_key, path, len(payload), digest)
        with self.lock:
            self.issued[uri] = resource
            if len(self.issued) > _RESOURCE_SLOTS:
                self.issued.pop(next(iter(self.issued))).path.unlink(missing_ok=True)
        return uri

    def read(self, uri: str, named: Path | None) -> bytes:
        """Read an issued snapshot through the saved-answer owner in its original scope."""
        try:
            workspace, _, _ = _workspace(named)
        except (LocalResearchClientError, WorkspaceDataRootRefusal) as error:
            raise _resource_refusal("local_client.workspace_mismatch") from error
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


def _tool_result(reply: _OwnerReply, resources: _Resources) -> types.CallToolResult:
    answer = reply.answer
    code = refusal_code(answer)
    if code:
        words = refusal_words(code)
        answer = {**words, **error_projection(answer), **answer, "failure_code": code}
    rendered = json.dumps(answer, ensure_ascii=False)
    if reply.raw is not None and len(rendered.encode("utf-8")) > _SUMMARY_BYTES:
        uri = resources.save(reply)
        fields = (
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
        )
        summary = {
            **{key: answer[key] for key in fields if key in answer},
            "representation": "alphalattice.mcp-result-summary.v1",
            "resource_uri": uri,
        }
        compact = compact_display(answer, budget=_SUMMARY_BYTES - 1024)
        answer = {**summary, "summary": compact["data"]}
        rendered = json.dumps(answer, ensure_ascii=False)
        if len(rendered.encode("utf-8")) > _SUMMARY_BYTES:
            answer = summary
            rendered = json.dumps(answer, ensure_ascii=False)
    return types.CallToolResult(
        isError=code is not None,
        structuredContent=answer,
        content=[types.TextContent(type="text", text=rendered)],
    )


def tool_request(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Check tool input and prepare its registered workspace operation."""
    validator = _VALIDATORS.get(name)
    if (
        validator is None
        or not validator.is_valid(arguments)
        or type(arguments.get("limit", 1)) is not int
        or (name == "wait_task" and not isfinite(arguments["deadline_seconds"]))
    ):
        raise McpError(
            types.ErrorData(code=types.INVALID_PARAMS, message="Unknown tool or invalid arguments")
        )
    operation = TOOLS[name][0]
    document = {"operation": operation, **arguments}
    if operation == "ACTIVITY_LIST":
        document.setdefault("limit", 10)
    if name == "wait_task":
        document.pop("deadline_seconds")
    if name == "resolve_data_issue":
        document.pop("task_id", None)
    return document


def _server(
    named: Path | None,
    bind: Callable[[Path], AbstractContextManager[None]],
    resources: _Resources,
) -> Server:
    ((_, installed_version),) = package_versions(("alphalattice",))
    server = Server("alphalattice", version=installed_version)

    async def list_tools(_: types.ListToolsRequest) -> types.ServerResult:
        tools = [
            types.Tool(name=name, description=description, inputSchema=schema)
            for name, (_, description, schema) in TOOLS.items()
        ]
        return types.ServerResult(types.ListToolsResult(tools=tools))

    async def list_resources(_: types.ListResourcesRequest) -> types.ServerResult:
        return types.ServerResult(types.ListResourcesResult(resources=[]))

    async def read_resource(request: types.ReadResourceRequest) -> types.ServerResult:
        uri = request.params.uri
        payload = await asyncio.to_thread(resources.read, str(uri), named)
        content = types.TextResourceContents(
            uri=uri, mimeType="application/json", text=payload.decode("utf-8")
        )
        return types.ServerResult(types.ReadResourceResult(contents=[content]))

    async def call_tool(request: types.CallToolRequest) -> types.ServerResult:
        name, arguments = request.params.name, request.params.arguments or {}
        document = tool_request(name, arguments)
        deadline = None
        progress = None
        active = True
        if name == "wait_task":
            wait_deadline = monotonic() + float(arguments["deadline_seconds"]) * 0.8
            deadline = wait_deadline
            context = server.request_context
            if context.meta is not None and (token := context.meta.progressToken) is not None:
                loop = asyncio.get_running_loop()

                async def notify(count: int, total: int) -> None:
                    if active:
                        await context.session.send_progress_notification(token, count, total)

                def report(count: int, total: int) -> None:
                    sent = asyncio.run_coroutine_threadsafe(notify(count, total), loop)
                    try:
                        sent.result(timeout=max(0.0, wait_deadline - monotonic()))
                    except TimeoutError:
                        sent.cancel()

                progress = report
        try:
            with host_contact_lifetime() as disconnect:
                read = asyncio.create_task(
                    asyncio.to_thread(
                        _request,
                        named,
                        bind,
                        document,
                        deadline=deadline,
                        progress=progress,
                        approval_task_id=(
                            arguments.get("task_id") if name == "resolve_data_issue" else None
                        ),
                    )
                )
                try:
                    reply = await asyncio.shield(read)
                except asyncio.CancelledError:
                    active = False
                    disconnect()
                    with CancelScope(shield=True), suppress(Exception):
                        await read
                    raise
            return types.ServerResult(await asyncio.to_thread(_tool_result, reply, resources))
        except Exception as error:
            raise McpError(
                types.ErrorData(code=types.INTERNAL_ERROR, message="Unable to read the workspace")
            ) from error

    server.request_handlers[types.ListToolsRequest] = list_tools
    server.request_handlers[types.ListResourcesRequest] = list_resources
    server.request_handlers[types.ReadResourceRequest] = read_resource
    # The SDK call decorator converts every raised exception into a tool result.
    # A malformed call must remain a JSON-RPC error.
    server.request_handlers[types.CallToolRequest] = call_tool
    return server


async def _serve(server: Server, protocol: TextIO) -> None:
    async with stdio_server(stdout=wrap_file(protocol)) as (incoming, outgoing):
        await server.run(incoming, outgoing, server.create_initialization_options())


def run(protocol: TextIO, bind: Callable[[Path], AbstractContextManager[None]]) -> int:
    """Serve on the descriptor the installed entry reserved, until stdin ends."""
    parser = argparse.ArgumentParser(prog="alphalattice-mcp")
    parser.add_argument(
        "--workspace", type=Path, help="Workspace to serve. Defaults to the current agent binding."
    )
    named = parser.parse_args().workspace
    with TemporaryDirectory(prefix="alphalattice-mcp-") as scratch:
        asyncio.run(_serve(_server(named, bind, _Resources(Path(scratch))), protocol))
    return 0
