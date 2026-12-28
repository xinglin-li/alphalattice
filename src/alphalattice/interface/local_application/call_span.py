"""One CLI invocation as one span: begun by the CLI, carried to the Host as W3C context, ended.

`cli.main` begins the invocation's span (`begin`): in the trace the caller's TRACEPARENT names, or
a new one, so each invocation is its own trace's root unless the caller joins it to theirs. While
the command runs, the process's own TRACEPARENT names the span and its BAGGAGE adds the span's
start, parent and command under `alphalattice.call_`; every request sends both, so each Host step is
the span's child. The Host reads the span from a request's headers (`request_call`), records it as
started the first time it sees it, and ends it when the command ends (`end`, the `CALL_PATH`
route), with its exit code and, for a refusal, its public code. The SDK and the Host's history are
imported by the Host alone.
"""

from __future__ import annotations

import json
import re
import secrets
from collections.abc import Callable, Collection, Iterator, Mapping, MutableMapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import date
from math import isfinite
from pathlib import Path
from time import monotonic
from typing import Any, Final
from urllib.parse import quote, unquote, urlsplit
from uuid import UUID

from alphalattice.capabilities.domain_contracts import telemetry_names as telemetry
from alphalattice.interface.local_application.cli_contract import (
    CLIENT_HEADER,
    INSTANCE_HEADER,
    MCP_APP_HEADER,
    MCP_TOOL_HEADER,
    REQUEST_PROVENANCE,
    WORKSPACE_HEADER,
    RequestProvenance,
    agent_provenance_headers,
    command_table,
)
from alphalattice.interface.local_application.cli_profile import LOCAL_COMMANDS, ROOT_COMMANDS
from alphalattice.interface.local_application.thin_cli import loopback_connection
from alphalattice.kernel.clock import wall_time_ns
from alphalattice.kernel.config import AGENT_HOSTS, Change, declare
from alphalattice.kernel.identity import BLAKE3_PATTERN
from alphalattice.kernel.telemetry import observing_call_inputs

CALL_PATH: Final = "/api/client/call"
"""Where a command ends its span at the Host its requests reached."""
_INPUT_LINE_BYTES = 4096
_SELECT_CHARS = 2000
_NAME = re.compile(r"[\w][\w .-]{0,159}")
_TICKER = re.compile(r"[A-Z0-9][A-Z0-9.-]{0,11}")
_TRACEPARENT = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}$")
_KEYS: Final = (
    telemetry.ALPHALATTICE_CALL_STARTED_US,
    telemetry.ALPHALATTICE_CALL_PARENT,
    telemetry.ALPHALATTICE_COMMAND,
)


@dataclass(frozen=True, slots=True)
class CallSpan:
    """One invocation's span; `workspace` is where the CLI ends it, unknown to the Host."""

    trace: str
    span: str
    parent: str | None
    started_us: int
    command: str
    workspace: Path | None = None
    inputs: dict[str, Any] | None = None
    terminal: bool = False
    app: str | None = None
    tool_fields: tuple[str, ...] = ()


CALL: ContextVar[CallSpan | None] = ContextVar("alphalattice_call", default=None)
"""The invocation this process runs: begun by `cli.main`, given its workspace once resolved."""
_REPLACED: ContextVar[dict[str, str | None]] = ContextVar("alphalattice_call_replaced")
"""The caller's own TRACEPARENT and BAGGAGE, which `begin` replaced and `end` restores."""
REQUEST_CALL: ContextVar[CallSpan | None] = ContextVar("alphalattice_request_call", default=None)
"""The invocation the request the Host's boundary is running comes from: set by `web.py`."""


@contextmanager
def resolving_inputs(document: Mapping[str, Any], operation: str) -> Iterator[dict[str, Any]]:
    """Correlate positive owner observations with this request's declared selectors."""
    kinds, selects = input_kinds("", operation)
    eligible = {name: document[name] for name in kinds.keys() | selects if name in document}
    references = {
        name: supplied
        for name, supplied in eligible.items()
        if any(
            _identity_type(spec) and _matches(supplied, spec, resolved=True)
            for spec in kinds.get(name, ())
        )
    }
    observed_ids: set[str] = set()
    sought = {
        value
        for supplied in references.values()
        for value in (supplied if isinstance(supplied, list) else [supplied])
        if isinstance(value, str)
    }
    values: dict[str, Any] = {}

    def observe(field: str | None, supplied: object, value: object) -> None:
        if field is None:
            if isinstance(value, str) and value in sought:
                observed_ids.add(value)
        elif field in eligible and eligible[field] == supplied:
            values[field] = value

    try:
        with observing_call_inputs(observe):
            yield values
    finally:
        for name, supplied in references.items():
            ids = supplied if isinstance(supplied, list) else [supplied]
            if observed_ids.issuperset(ids):
                values[name] = supplied


def _identity_type(spec: Mapping[str, Any]) -> bool:
    return spec["kind"] == "id" or (
        spec["kind"] == "list" and all(_identity_type(item) for item in spec["items"])
    )


def _trace_environment(
    environ: Mapping[str, str], values: Mapping[str, str | None], *, kind: str
) -> None:
    """Change the forwarded caller's mapping or declare the local process's trace settings."""
    if isinstance(environ, MutableMapping):
        for name, value in values.items():
            if value is None:
                environ.pop(name, None)
            else:
                environ[name] = value
    else:
        declare(Change(kind, values), native=True)


def begin(
    environ: Mapping[str, str],
    command: str,
    *,
    inputs: dict[str, Any] | None = None,
    terminal: bool = False,
) -> None:
    """Begin this invocation's span and name it in `environ` for every request it sends, keeping
    the TRACEPARENT and BAGGAGE it replaces for `end` to restore."""
    named = _TRACEPARENT.match(environ.get("TRACEPARENT", "").strip())
    trace, parent = (named.group(1), named.group(2)) if named else (secrets.token_hex(16), None)
    form = "".join(c for c in command if " " <= c <= "~")[:200] or "-"
    call = CallSpan(
        trace,
        secrets.token_hex(8),
        parent,
        wall_time_ns() // 1000,
        form,
        inputs=inputs,
        terminal=terminal,
    )
    saved = {name: environ.get(name) for name in ("TRACEPARENT", "BAGGAGE")}
    own = zip(_KEYS, (str(call.started_us), parent or "-", quote(form, safe="")), strict=True)
    entries = [f"{key}={value}" for key, value in own]
    _trace_environment(
        environ,
        {
            "TRACEPARENT": f"00-{trace}-{call.span}-01",
            "BAGGAGE": ",".join(filter(None, (saved["BAGGAGE"], *entries))),
        },
        kind="cli-trace-start",
    )
    _REPLACED.set(saved)
    CALL.set(call)


def _id(value: str) -> bool:
    if re.fullmatch(BLAKE3_PATTERN, value) or re.fullmatch(r"[0-9a-f]{64}", value):
        return True
    try:
        return str(UUID(value)) == value.lower()
    except ValueError:
        return False


def _day(value: str) -> bool:
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _matches(value: Any, spec: Mapping[str, Any], *, resolved: bool) -> bool:
    """Read a value only in the shape the command's input schema declares."""
    kind = spec["kind"]
    if kind == "choice":
        return any(type(value) is type(choice) and value == choice for choice in spec["values"])
    if kind == "number":
        return (type(value) is int and value.bit_length() <= 64) or (
            type(value) is float and isfinite(value)
        )
    if kind == "integer":
        return type(value) is int and value.bit_length() <= 64
    if kind == "boolean":
        return type(value) is bool
    if kind == "list":
        return (
            isinstance(value, (list, tuple))
            and 0 < len(value) <= 20
            and all(
                any(_matches(item, option, resolved=resolved) for option in spec["items"])
                for item in value
            )
        )
    if not isinstance(value, str) or len(value) > 160:
        return False
    if kind == "day":
        return _day(value)
    if not resolved:
        return False
    if kind == "id":
        return _id(value)
    pattern = {"name": _NAME, "ticker": _TICKER}.get(kind)
    return pattern is not None and pattern.fullmatch(value) is not None


def input_kinds(
    command: str, operation: str | None = None
) -> tuple[dict[str, Any], frozenset[str]]:
    """The generated input types and SELECT position of this CLI command's operations."""
    table = command_table()
    operations = (operation,) if operation is not None else table["commands"].get(command, ())
    allowed = {field for op in operations for field in _declared_fields(op)}
    types = table.get("recorded_inputs", {})
    selects = table.get("recorded_selects", {})
    return (
        {field: types[field] for field in allowed if field in types},
        frozenset(selects[op] for op in operations if op in selects),
    )


def _declared_fields(operation: str) -> Collection[str]:
    return tuple(command_table()["fields"].get(operation, {}).get("allowed", ()))


def project_inputs(
    command: str,
    supplied: Mapping[str, Any],
    *,
    fields: Collection[str],
    operation: str | None = None,
    agent: bool = False,
    resolved: Mapping[str, Any] | None = None,
    scan: Callable[[Any], list[str]] | None = None,
) -> dict[str, Any]:
    """One bounded line of declared inputs, with owner proof for selectors and SELECTs."""
    kinds, selects = input_kinds(command, operation)
    confirmations = {} if resolved is None else resolved
    values: dict[str, Any] = {}
    left = ["unknown"] if supplied.keys() - fields else []
    for field in sorted(supplied.keys() & fields):
        if len(left) + len(values) >= 48:
            break
        proposed = supplied[field]
        trusted = field in confirmations
        value = confirmations.get(field, proposed)
        select = (
            trusted
            and agent
            and field in selects
            and isinstance(value, str)
            and 0 < len(value) <= _SELECT_CHARS
            and value.isprintable()
        )
        typed = any(_matches(value, spec, resolved=trusted) for spec in kinds.get(field, ()))
        if (select or typed) and not (scan is not None and scan(value)):
            values[field] = value
        else:
            left.append(field)
    left_out = sorted(set(left))
    line = {"values": values, "left_out": left_out}
    if len(_json(line).encode()) > _INPUT_LINE_BYTES:
        return {"values": {}, "left_out": sorted(set(values) | set(left_out))}
    return line


def operation_inputs(
    command: str,
    operation: str,
    document: Mapping[str, Any],
    *,
    agent: bool,
    resolved: Mapping[str, Any],
    scan: Callable[[Any], list[str]],
) -> dict[str, Any]:
    """Use the exact operation's schema at the Host boundary, including refused input."""
    return project_inputs(
        command,
        {key: value for key, value in document.items() if key != "operation"},
        fields=_declared_fields(operation),
        operation=operation,
        agent=agent,
        resolved=resolved,
        scan=scan,
    )


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def at(workspace: Path) -> None:
    """Name the workspace whose Host this invocation's span ends at."""
    if (call := CALL.get()) is not None:
        CALL.set(replace(call, workspace=workspace))


def unplaced() -> bool:
    """Whether this invocation has begun and no workspace is named for its end yet."""
    call = CALL.get()
    return call is not None and call.workspace is None


def end(
    environ: Mapping[str, str], code: int, *, reached: bool = True, why: str | None = None
) -> None:
    """End this invocation's span at its workspace's Host with its exit code and, where it
    refused, the public code its answer gave (`why`), then restore what `begin` replaced. A
    command with no workspace, one that found no Host (`reached` False), or whose Host is gone,
    ends nothing: the span stays started, and the answer stands."""
    call = CALL.get()
    if call is None:
        return
    try:
        if call.workspace is not None and reached:
            _send_end(call, call.workspace, code, why, environ)
    finally:
        _trace_environment(environ, _REPLACED.get(), kind="cli-trace-end")


def _send_end(
    call: CallSpan, workspace: Path, code: int, why: str | None, environ: Mapping[str, str]
) -> None:
    """One request to the Host, authenticated as every request of this command is."""
    import http.client  # lazy: only a command with a workspace ends its span at a Host

    from alphalattice.interface.local_application import client  # lazy: the CLI's, not the Host's

    try:
        connection = client.LocalResearchConnection.read(workspace)
    except (OSError, ValueError, client.LocalResearchClientError):
        return
    port = urlsplit(connection.url).port
    headers = {
        "Content-Type": "application/json",
        CLIENT_HEADER: connection.token,
        WORKSPACE_HEADER: client.workspace_connection_key(workspace),
        INSTANCE_HEADER: connection.instance,
        **agent_provenance_headers(environ),
    }
    ended = {
        "ended_us": max(wall_time_ns() // 1000, call.started_us),
        "exit_code": code,
        **({telemetry.FAILURE_CODE: why} if why is not None else {}),
        **({telemetry.CALL_INPUTS: call.inputs} if call.inputs is not None else {}),
        **({"terminal": True} if call.terminal else {}),
    }
    timeout = 2.0
    exchange = loopback_connection(port, timeout, monotonic() + timeout)
    try:
        exchange.request("POST", CALL_PATH, body=client.request_body(ended), headers=headers)
        exchange.getresponse().read()
    except (OSError, http.client.HTTPException):
        return
    finally:
        exchange.close()


def application(headers: Mapping[str, str]) -> str | None:
    """An MCP handshake's app, using the declared ID where it named a declared app."""
    sent = headers.get(MCP_APP_HEADER, "")
    if not 0 < len(sent) <= 1440:
        return None
    line, *_ = unquote(sent).split("\n", 1)
    line = line.strip()[:120]
    if not line or not line.isprintable():
        return None
    from alphalattice.foundation.data_layer.admit import secrets_in  # lazy: Host log policy

    if secrets_in(line):
        return None
    name = line.casefold()
    for key, app in AGENT_HOSTS.items():
        if name in (key, app.title.casefold()):
            return key
    return line


def tool_fields(
    headers: Mapping[str, str], declared: Callable[[str], Collection[str]]
) -> tuple[str, ...] | None:
    """Read the incoming names only where the registered tool declares them."""
    encoded = headers.get(MCP_TOOL_HEADER, "")
    if not encoded:
        return None
    if len(encoded) > _INPUT_LINE_BYTES:
        return ("unknown",)
    try:
        decoded = json.loads(encoded)
    except (ValueError, RecursionError):
        return ("unknown",)
    if not isinstance(decoded, list) or len(decoded) != 2:
        return ("unknown",)
    name, supplied = decoded
    if not isinstance(name, str) or not isinstance(supplied, list) or len(supplied) > 48:
        return ("unknown",)
    fields = declared(name)
    return tuple(
        sorted(
            {
                field if isinstance(field, str) and field in fields else "unknown"
                for field in supplied
            }
        )
    )


def request_call(headers: Mapping[str, str]) -> CallSpan | None:
    """The invocation a request comes from, read from its W3C headers at the Host's boundary;
    None for a request no CLI invocation sent. A malformed one is refused by name."""
    entries = dict(
        part.strip().split("=", 1)
        for part in headers.get("baggage", "").split(",")
        if part.strip().startswith(_KEYS)
    )
    if not entries:
        return None
    named = _TRACEPARENT.match(headers.get("traceparent", ""))
    started, parent = entries.get(_KEYS[0], ""), entries.get(_KEYS[1], "")
    command = unquote(entries.get(_KEYS[2], ""))
    form_ok = 0 < len(command) <= 200 and all(" " <= c <= "~" for c in command)
    parent_ok = parent == "-" or re.fullmatch(r"[0-9a-f]{16}", parent) is not None
    if named is None or not (started.isdigit() and len(started) <= 19 and parent_ok and form_ok):
        raise ValueError("local_web.call_context_invalid")
    span_parent = None if parent == "-" else parent
    return CallSpan(
        named.group(1),
        named.group(2),
        span_parent,
        int(started),
        command if _declared_command(command) else "unknown",
        app=application(headers),
    )


def _declared_command(command: str) -> bool:
    return (
        command in command_table()["commands"]
        or command in ROOT_COMMANDS
        or any(command == " ".join(local.words) for local in LOCAL_COMMANDS)
    )


def record(
    call: CallSpan,
    provenance: RequestProvenance | None,
    ended: tuple[int, int] | None = None,
    why: str | None = None,
    inputs: dict[str, Any] | None = None,
    terminal: bool = False,
) -> None:
    """Record an invocation's span in the Host's history: live at its first request, ended with
    its end and exit code, and why it refused. Its caller's session and vendor carry their GenAI
    names."""
    from alphalattice.foundation.data_layer.history import call as recorded  # lazy: the Host's

    who = provenance or RequestProvenance()
    ids: dict[str, Any] = {
        telemetry.COMMAND: call.command,
        telemetry.AGENT_APP: who.vendor or call.app or ("terminal" if terminal else "unknown"),
    }
    if inputs is not None:
        ids[telemetry.CALL_INPUTS] = _json(inputs)
    if who.vendor is not None and who.session is not None:
        ids[telemetry.GEN_AI_CONVERSATION_ID] = who.session
        if (provider := AGENT_HOSTS[who.vendor].provider) is not None:
            ids[telemetry.GEN_AI_PROVIDER_NAME] = provider
        if who.vendor == "codex":  # its thread is one agent's; Claude Code names no subagent
            ids[telemetry.GEN_AI_AGENT_ID] = who.session
    if who.goal_id is not None:
        ids[telemetry.GOAL_ID] = who.goal_id
    if why is not None:
        ids[telemetry.FAILURE_CODE] = why
    recorded(
        (call.trace, call.span, call.parent),
        call.started_us,
        ids,
        caller=None if who.session is None else ("agent", who.session),
        conversation=who.session,
        ended=ended,
    )


def ended(
    _query: Mapping[str, list[str]],
    payload: dict[str, Any],
    *,
    option_fields: Callable[[str], Collection[str]] | None = None,
) -> object:
    """The `CALL_PATH` route: end the invocation the request comes from, with its exit code and
    the public code of its refusal; a client before that code sends none."""
    from alphalattice.interface.local_application import failure_codes  # lazy: the Host's

    why = payload.get(telemetry.FAILURE_CODE)
    call, at_us, code = REQUEST_CALL.get(), payload.get("ended_us"), payload.get("exit_code")
    if call is None:
        raise ValueError("local_web.call_context_missing")
    if type(at_us) is not int or type(code) is not int or at_us < call.started_us:
        raise ValueError("local_web.call_end_invalid")
    if why is not None and failure_codes.safe_failure_code(why) is None:
        raise ValueError("local_web.call_end_invalid")
    from alphalattice.foundation.data_layer.admit import secrets_in  # lazy: Host log policy
    from alphalattice.foundation.data_layer.history_runtime import call_inputs  # lazy: Host state

    who = REQUEST_PROVENANCE.get()
    incoming = payload.get(telemetry.CALL_INPUTS)
    inputs = None
    if option_fields is not None and isinstance(incoming, dict):
        values, left = incoming.get("values"), incoming.get("left_out")
        if (
            isinstance(values, dict)
            and isinstance(left, list)
            and len(values) + len(left) <= 48
            and all(isinstance(field, str) for field in left)
        ):
            refused = why and why.partition(":")[0] == "local_client.usage_invalid"
            proposed = dict.fromkeys((*left, *call.tool_fields)) | values
            inputs = project_inputs(
                call.command,
                dict.fromkeys(proposed) if refused else proposed,
                fields=frozenset(option_fields(call.command)) | frozenset(call.tool_fields),
                agent=call.app is not None or (who is not None and who.vendor is not None),
                resolved={} if refused else call_inputs(call.trace, call.span),
                scan=secrets_in,
            )
    record(
        call,
        who,
        ended=(at_us, code),
        why=why,
        inputs=inputs,
        terminal=payload.get("terminal") is True,
    )
    return {"status": "RECORDED"}


__all__ = [
    "CALL",
    "CALL_PATH",
    "REQUEST_CALL",
    "CallSpan",
    "at",
    "begin",
    "end",
    "ended",
    "record",
    "request_call",
    "unplaced",
]
