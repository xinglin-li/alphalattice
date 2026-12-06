"""Model-oriented workspace reads through the registered Host operations."""

from __future__ import annotations

import argparse
import asyncio
import json
from collections.abc import Callable
from contextlib import AbstractContextManager, suppress
from importlib import import_module
from pathlib import Path
from typing import Any, Protocol, TextIO, cast

from anyio import CancelScope, wrap_file
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.shared.exceptions import McpError

from alphalattice.capabilities.domain_contracts.environment import package_versions
from alphalattice.capabilities.domain_contracts.project_layout import WorkspaceDataRootRefusal

from .cli import _workspace, workspace_data_root_refusal
from .cli_contract import (
    client_failure,
    error_projection,
    operation_schema,
    refusal_code,
    refusal_words,
    worded,
)
from .client import COMPACT_UUID_REFERENCE, attached
from .failure_codes import LocalResearchClientError, client_recovery_fields, host_contact_error
from .portfolio_research import request_document_schema
from .thin_cli import (
    DEFAULT_HTTP_WAIT_SECONDS,
    HostStartRefusal,
    host_contact_lifetime,
    one_command,
)


def _schema(fields: tuple[str, ...], *, required: bool = False) -> dict[str, Any]:
    field_set = frozenset(fields)
    registered = operation_schema(
        request_document_schema(field_set), list(fields), required=field_set
    )
    properties = registered["properties"]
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
        "required": list(fields) if required else [],
        "additionalProperties": False,
    }


_TOOLS = {
    "workspace_overview": (
        "WORKSPACE_SHOW",
        "Read the workspace's inputs, recent studies, and suggested next steps.",
        _schema(()),
    ),
    "recent_activity": (
        "ACTIVITY_LIST",
        "Read recent workspace activity. To continue, pass the returned cursor as after.",
        _schema(("after", "limit")),
    ),
    "read_goal": (
        "GOAL_SHOW",
        "Read a Goal's current instructions and evidence by its Goal ID.",
        _schema(("goal_id",), required=True),
    ),
    "task_status": (
        "STATUS",
        "Read a Task's current state and available recovery actions by its Task ID.",
        _schema(("task_id",), required=True),
    ),
}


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
    for name, (_, _, schema) in _TOOLS.items()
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


def _request(
    named: Path | None,
    bind: Callable[[Path], AbstractContextManager[None]],
    document: dict[str, Any],
) -> dict[str, Any]:
    """Open this invocation's Host contact and submit the selected operation once."""
    workspace: Path | None = None
    with one_command():
        try:
            workspace, _, _ = _workspace(named)
            with bind(workspace):
                return attached(workspace).request(document)
        except HostStartRefusal as error:
            if error.contact is None:
                return error.answer
            return _local_refusal(host_contact_error(error.contact), document, workspace)
        except WorkspaceDataRootRefusal as error:
            return workspace_data_root_refusal(error)
        except LocalResearchClientError as error:
            return _local_refusal(error, document, workspace)


def _tool_result(answer: dict[str, Any]) -> types.CallToolResult:
    code = refusal_code(answer)
    if code:
        words = refusal_words(code)
        answer = {**words, **error_projection(answer), **answer, "failure_code": code}
    return types.CallToolResult(
        isError=code is not None,
        structuredContent=answer,
        content=[types.TextContent(type="text", text=json.dumps(answer, ensure_ascii=False))],
    )


def tool_request(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Check tool input and prepare its registered workspace read."""
    validator = _VALIDATORS.get(name)
    if (
        validator is None
        or not validator.is_valid(arguments)
        or type(arguments.get("limit", 1)) is not int
    ):
        raise McpError(
            types.ErrorData(code=types.INVALID_PARAMS, message="Unknown tool or invalid arguments")
        )
    operation = _TOOLS[name][0]
    document = {"operation": operation, **arguments}
    if operation == "ACTIVITY_LIST":
        document.setdefault("limit", 10)
    return document


def _server(named: Path | None, bind: Callable[[Path], AbstractContextManager[None]]) -> Server:
    ((_, installed_version),) = package_versions(("alphalattice",))
    server = Server("alphalattice", version=installed_version)

    async def list_tools(_: types.ListToolsRequest) -> types.ServerResult:
        tools = [
            types.Tool(name=name, description=description, inputSchema=schema)
            for name, (_, description, schema) in _TOOLS.items()
        ]
        return types.ServerResult(types.ListToolsResult(tools=tools))

    async def call_tool(request: types.CallToolRequest) -> types.ServerResult:
        document = tool_request(request.params.name, request.params.arguments or {})
        try:
            with host_contact_lifetime() as disconnect:
                read = asyncio.create_task(asyncio.to_thread(_request, named, bind, document))
                try:
                    answer = await asyncio.shield(read)
                except asyncio.CancelledError:
                    disconnect()
                    with CancelScope(shield=True), suppress(Exception):
                        await read
                    raise
            return types.ServerResult(_tool_result(answer))
        except Exception as error:
            raise McpError(
                types.ErrorData(code=types.INTERNAL_ERROR, message="Unable to read the workspace")
            ) from error

    server.request_handlers[types.ListToolsRequest] = list_tools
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
    asyncio.run(_serve(_server(named, bind), protocol))
    return 0
