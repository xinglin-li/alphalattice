"""Read-only transport to the running Host."""

from __future__ import annotations

import argparse
import codecs
import http.client
import json
import math
import os
import re
import subprocess
import sys
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import partial
from itertools import count
from pathlib import Path
from threading import Lock, Timer
from types import MappingProxyType
from typing import (
    TYPE_CHECKING,
    Any,
    BinaryIO,
    Final,
    Literal,
    NamedTuple,
    Self,
    TextIO,
    TypedDict,
    cast,
)
from urllib.parse import urlencode, urlsplit
from uuid import UUID, uuid4

if TYPE_CHECKING:
    from alphalattice.protocols.actor_execution.bundles import AgentBundleRecord

from alphalattice.capabilities.domain_contracts.own_file import with_whole_paths
from alphalattice.capabilities.domain_contracts.project_layout import (
    WorkspaceDataRootRefusal,
    bundle_workspace_location,
    review_folder_requires_binding,
)
from alphalattice.capabilities.domain_contracts.waits import CEILING as WAIT_CEILING
from alphalattice.capabilities.domain_contracts.waits import pause, spaced
from alphalattice.interface.local_application import answer_heads, cli_contract, cli_invocation
from alphalattice.interface.local_application.cli_contract import (
    AGENT_SESSION_HEADER,
    AGENT_VENDOR_HEADER,
    ANALYST_DISPATCH_HEADER,
    ANSWER_LANGUAGE,
    BUNDLE_WORKSPACE,
    CLIENT_HEADER,
    EXIT_CODES,
    INSTANCE_HEADER,
    LANGUAGE_HEADER,
    LEAD_STEP,
    LEAD_STEP_HEADER,
    LINE_AGAIN,
    MAXIMUM_REQUEST_BODY_BYTES,
    PERSON_WORDS,
    PERSON_WORDS_HEADER,
    READ_OPERATIONS,
    READ_VIEW,
    READS_ONLY_HEADER,
    ROAD_WAIT_EXPIRED,
    SECTOR_DEVELOPMENT_PUBLISH_PATH,
    STEP_FIELDS,
    STORE_WORK,
    WAIT_EXITS,
    WORKBENCH_LINK_PATH,
    WORKBENCH_OFFER,
    WORKBENCH_OPEN_PATH,
    WORKBENCH_SHOW_PATH,
    WORKSPACE_FROM,
    WORKSPACE_HEADER,
    WORKSPACE_PURPOSE_HEADER,
    Outcome,
    WorkspacePurpose,
    agent_provenance_headers,
    agent_session,
    answer_json,
    bundle_command,
    choices,
    client_refusal,
    command,
    command_table,
    display_answer,
    entry,
    envelope,
    host_checked,
    join,
    named_read,
    offered_requests,
    outcome_of,
    output_retry,
    printed_json,
    printed_size,
    reads_stdin,
    refusal_code,
    refused,
    replace_line_option,
    shell,
    task_runs,
    task_state,
    wait_event,
    worded,
)
from alphalattice.interface.local_application.cli_contract import (
    follow_returns as _follow_returns,
)
from alphalattice.interface.local_application.cli_contract import (
    output_fields as output_fields,
)
from alphalattice.interface.local_application.cli_contract import (
    with_read_commands as _with_read_commands,
)
from alphalattice.interface.local_application.cli_invocation import cli_print as print
from alphalattice.interface.local_application.cli_profile import AGENT_COMMANDS
from alphalattice.interface.local_application.failure_codes import (
    DOCUMENT_REFUSALS,
    client_recovery_fields,
    host_contact_error,
)
from alphalattice.interface.local_application.failure_codes import (
    LocalResearchClientError as LocalResearchClientError,
)
from alphalattice.interface.local_application.host_lookup import failure_with_hosts
from alphalattice.interface.local_application.message_catalog import language_of
from alphalattice.interface.local_application.request_offers import stand_in
from alphalattice.interface.local_application.review_evidence import (
    REVIEW_DETAIL,
    analyst_bundle_actions,
    analyst_bundle_requests,
    read_resumed,
    review_bundle_request,
    review_prepared,
    select_preparation,
)
from alphalattice.interface.local_application.shown_pages import told_pages
from alphalattice.interface.local_application.thin_cli import (
    DEFAULT_HTTP_WAIT_SECONDS as DEFAULT_HTTP_WAIT_SECONDS,
)
from alphalattice.interface.local_application.thin_cli import (
    DELIVERY_LOST,
    HOST_READY_SECONDS,
    OPERATIONS_PATH,
    HostContact,
    agent_session_values,
    connect_current_host,
    connection_path,
    connection_port,
    delivery_loss,
    endpoint_path,
    issued_workspace_key,
    loopback_connection,
)
from alphalattice.interface.local_application.thin_cli import (
    ENDPOINT_FOLDER as ENDPOINT_FOLDER,
)
from alphalattice.interface.local_application.thin_cli import (
    workspace_connection_key as workspace_connection_key,
)
from alphalattice.interface.local_application.tool_table import FIGURES
from alphalattice.interface.local_application.wire import _json_value as _json_value
from alphalattice.interface.local_application.wire import request_body as request_body
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.config import (
    AGENT_HOSTS,
    LEGACY_BINDING_APP,
    TERMINAL_SETUP_APP,
    agent_app,
    longest_wait,
    one_agent,
)
from alphalattice.kernel.files import (
    path_spelling,
    publish_new,
    read_held,
    replace_with_retry,
    resolved_path,
)
from alphalattice.kernel.identity import (
    BLAKE3_TAG,
    blake3_digest,
    blake3_hex,
    is_blake3,
    seal_bytes,
)

REFERENCE_LEDGER_NAME = "reference-ledger.txt"
"""Issued hashes and ids beside the connection."""
WHOLE_REFERENCE = re.compile(
    rf"\b(?:{BLAKE3_TAG}[0-9a-f]{{64}}|(?<!{BLAKE3_TAG})[0-9a-f]{{64}}"
    r"|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b"
)
"""Tagged BLAKE3 digest, SHA-256 or UUID."""


@dataclass(frozen=True, slots=True)
class LocalResearchConnection:
    """Describe a workspace's local Host connection.

    The Host writes this descriptor at start, and each client call reads it
    locally to locate and authenticate to that Host.
    """

    workspace: str
    workspace_id: str
    url: str
    instance: str
    token: str = field(repr=False)
    schema_id: Literal["local-research-connection"] = "local-research-connection"
    build_version: str | None = None
    build_code: str | None = None
    build_stamp: str | None = None
    launch: str | None = None

    def __post_init__(self) -> None:
        """Reject malformed or non-loopback connection descriptors.

        Raises:
            ValueError: If the descriptor is malformed or points outside loopback.
        """
        connection_port(
            self.schema_id, self.workspace, self.workspace_id, self.url, self.instance, self.token
        )
        if self.launch not in (None, "foreground", "detached"):
            raise ValueError("local_client.connection_unreadable")

    @property
    def workspace_key(self) -> str:
        """The key this connection's Host issued, including for an older drive spelling."""
        return issued_workspace_key(Path(self.workspace))

    def to_json(self) -> str:
        """Serialize the connection descriptor for its controlled local file.

        Returns:
            Compact JSON including the local authentication token.
        """
        return json.dumps(
            {
                "schema_id": self.schema_id,
                "workspace": self.workspace,
                "workspace_id": self.workspace_id,
                "url": self.url,
                "instance": self.instance,
                "token": self.token,
                "build_version": self.build_version,
                "build_code": self.build_code,
                "build_stamp": self.build_stamp,
                **({"launch": self.launch} if self.launch is not None else {}),
            },
            separators=(",", ":"),
        )

    @staticmethod
    def path(workspace: Path, *, root: Path | None = None) -> Path:
        """Locate the endpoint record of `workspace`'s Host, beside its data root's lock.

        Args:
            workspace: The workspace whose Host's record is read.
            root: The Host's data root when it is not this process's (a Host served apart).

        Returns:
            The record's path in the data root's machine folder.

        Raises:
            LocalResearchClientError: If the path is a symlink or leaves that folder.
        """
        try:
            return connection_path(workspace) if root is None else endpoint_path(root, workspace)
        except ValueError as error:
            raise LocalResearchClientError(
                "local_client.connection_path_escapes_workspace"
            ) from error

    @classmethod
    def read(cls, workspace: Path, *, root: Path | None = None, current_only: bool = False) -> Self:
        """Read a bounded descriptor for this exact workspace.

        Args:
            workspace: The workspace expected by the client.
            root: The Host's data root when it is not this process's (a Host served apart).
            current_only: Require this installation's build for a passive follow.

        Returns:
            A validated connection to its running Host.

        Raises:
            LocalResearchClientError: If the Host or descriptor is unavailable or unsafe.
        """
        contact = connect_current_host(
            workspace,
            DEFAULT_HTTP_WAIT_SECONDS,
            mode="describe",
            root=root,
            current_only=current_only,
        )
        return cls._contact_descriptor(contact)

    @classmethod
    def _contact_descriptor(cls, contact: HostContact) -> Self:
        if contact.exchange is not None:
            contact.exchange.close()
        if contact.status != "SERVING" or contact.record is None:
            raise host_contact_error(contact)
        try:
            return cls(**cast(dict[str, Any], contact.record))
        except (TypeError, ValueError) as error:
            raise LocalResearchClientError("local_client.connection_unreadable") from error


def attached(workspace: Path, **options: Any) -> LocalResearchClient:
    """Attach a Host-backed command, starting it if its root admits a new Host."""
    return LocalResearchClient(workspace, answering=True, **options)


class LocalResearchClient:
    """Read the connection anew per invocation; never keep a last spec or result."""

    def __init__(
        self,
        workspace: Path,
        *,
        timeout: float = DEFAULT_HTTP_WAIT_SECONDS,
        goal: str | None = None,
        answering: bool = False,
        require_current_build: bool = False,
        root: Path | None = None,
    ):
        """Bind a client to one served workspace, its HTTP wait limit and a named goal.

        `answering` selects this installation's Host, retiring an authenticated older build
        and reporting when the caller should start the current one. A passive waiter sets
        `require_current_build` to verify discovery without changing the serving Host."""
        self.workspace = workspace.resolve()
        if answering:
            contact = connect_current_host(
                self.workspace, cli_invocation.time_left(timeout), mode="start"
            )
            self.connection = LocalResearchConnection._contact_descriptor(contact)
        elif require_current_build:
            self.connection = LocalResearchConnection.read(
                self.workspace, root=root, current_only=True
            )
        elif root is not None:
            self.connection = LocalResearchConnection.read(self.workspace, root=root)
        else:
            self.connection = LocalResearchConnection.read(self.workspace)
        self.timeout = timeout
        self.sender: tuple[str, str] | None = None
        """The agent session a server's client named for this call; None, the command's own."""
        self.workspace_purpose: WorkspacePurpose | None = None
        named = {"goal_id": goal}
        whole_references(named, self.workspace)  # `--goal` as the compact view shows it
        self.goal = named["goal_id"]

    def request(
        self,
        document: dict[str, Any] | None = None,
        *,
        include_context: bool = False,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """Send an operation or session read; return the owner's answer unchanged."""
        return self.exchange(document, include_context=include_context, timeout=timeout)[0]

    def exchange(
        self,
        document: dict[str, Any] | None = None,
        *,
        include_context: bool = False,
        timeout: float | None = None,
    ) -> tuple[dict[str, Any], bytes]:
        """Return the answer and exact transport bytes."""
        if document is None:
            document = {"operation": "WORKSPACE_SHOW" if include_context else "OPERATION_LIST"}
        if document.get("operation") == "WAKE_REGISTER" and "wake_codex_path" not in document:
            from alphalattice.interface.local_application.native_bridge import codex_command

            session = self.sender or agent_session(cli_invocation.environment())
            host = LEGACY_BINDING_APP if session is None else session[0]
            if agent_app(host).supports_wake and (path := codex_command(host=host)[0]) is not None:
                document = {**document, "wake_codex_path": path}
        document = cli_contract.reconcile_sql(document.get("operation"), document)
        document = with_whole_paths(document, cli_invocation.cwd())
        return self._exchange(OPERATIONS_PATH, document, timeout=timeout)

    def publish_sector_development(self, document: dict[str, Any]) -> dict[str, Any]:
        """Ask the served workspace to publish a Sector development experiment."""
        return self._exchange(SECTOR_DEVELOPMENT_PUBLISH_PATH, document)[0]

    def activity(
        self,
        *,
        after: str | None = None,
        limit: int | None = None,
        watch: tuple[str, ...] = (),
    ) -> dict[str, Any]:
        """One bounded page of workspace activity; reading records nothing."""
        return self.request(
            {
                "operation": "ACTIVITY_LIST",
                **({"after": after} if after else {}),
                **({"limit": limit} if limit is not None else {}),
                **({"watch": list(watch)} if watch else {}),
            }
        )

    def activity_recent(self, *, limit: int | None = None) -> dict[str, Any]:
        """The newest requests, grouped by agent session and goal; reading records nothing."""
        return _with_read_commands(
            self.request(
                {"operation": "ACTIVITY_RECENT", **({"limit": limit} if limit is not None else {})}
            ),
            _entry_of(self),
        )

    def publish_event(self, document: dict[str, Any]) -> dict[str, Any]:
        """Declare one event about this client's own work at the external-client level.

        The Host answers `APPENDED`, `REUSED_EXACT` for a replayed producer
        sequence, or a typed refusal. Nothing here claims product authority.
        """
        return self.request({"operation": "EVENT_DECLARE", "event": document})

    def request_at(self, path: str, document: dict[str, Any]) -> dict[str, Any]:
        """Send what a local command tells the Host at a route of its own."""
        return self._exchange(path, document)[0]

    def workbench_link(self) -> dict[str, Any]:
        """Read the serving Host's fresh Workbench offer."""
        return self._exchange(WORKBENCH_LINK_PATH, {})[0]

    def workbench_show(self) -> dict[str, Any]:
        """What the person has open in the Workbench, in words and by id. Nothing keeps it."""
        body = self._exchange(WORKBENCH_SHOW_PATH, {})[0]
        return body if refused(body) else told_pages(body, _entry_of(self))

    def trial_tuning(self, trial: str) -> dict[str, Any]:
        """Read a judged file's kept fit reports from its existing Workbench readback."""
        query = urlencode({"trial": trial, "view": "tuning"})
        return self._exchange("/api/workbench/try?" + query)[0]

    def workbench_open(self, record: str, company: str | None = None) -> dict[str, Any]:
        """Ask the page the person touched last to show a record, and say what the page did."""
        body = self._exchange(WORKBENCH_OPEN_PATH, {"record": record, "company": company})[0]
        words = worded("workbench.shown." + str(body.get("status", "")).lower())
        return body if refused(body) else {**body, "detail": (words or "").format(**body)}

    def bind_native_session(self, project: Path, *, usage: str = "read") -> dict[str, Any]:
        """Ask this workspace's Host to write its exact configured project's binding."""
        return self._exchange(
            "/api/client/session/bind", {"project": str(project), "usage": usage}
        )[0]

    def publish_native_event(self, project: Path, event: dict[str, Any]) -> dict[str, Any]:
        """Deliver a selected native event with sequence metadata written by the Host."""
        return self._exchange(
            "/api/client/session/event", {"project": str(project), "event": event}
        )[0]

    def read_external(
        self,
        *,
        before: int | None = None,
        observation_id: str | None = None,
        native_session_id: str | None = None,
    ) -> dict[str, Any]:
        """Read a page or Session span; observation_id selects one exact answer.

        `before` is exclusive. Invalid selectors/transport raise LocalResearchClientError.
        """
        if before is not None and (type(before) is not int or before <= 0):
            raise LocalResearchClientError("activity.cursor_invalid")
        if observation_id is not None:
            if (
                not isinstance(observation_id, str)
                or re.fullmatch(r"[\da-f-]{36}", observation_id) is None
            ):
                raise LocalResearchClientError("activity.observation_id_invalid")
            if before is not None or native_session_id is not None:
                raise LocalResearchClientError("activity.query_selection_conflict")
            return self._exchange("/api/activity/external?observation_id=" + observation_id)[0]
        query: dict[str, int | str] = {} if before is None else {"before": before}
        if native_session_id is not None:
            query["native_session_id"] = native_session_id
        suffix = "?" + urlencode(query) if query else ""
        return self._exchange("/api/activity/external" + suffix)[0]

    def cpu_budget(
        self, value: str | None = None, *, tasks_waiting: str | None = None
    ) -> dict[str, Any]:
        """Read or set the workspace's CPU budget, or how many Tasks may wait.

        A value of ``auto`` or a core count changes preparation speed, never
        research meaning; so does ``tasks_waiting``, ``auto`` or a number of
        Tasks. The answer includes machine load, the active budget and the queue.
        """
        if tasks_waiting is not None:
            return self.request({"operation": "CPU_BUDGET_SET", "tasks_waiting": tasks_waiting})
        if value is not None:
            return self.request({"operation": "CPU_BUDGET_SET", "cpu_budget": value})
        return self.request({"operation": "CPU_BUDGET_SHOW"})

    def _exchange(
        self,
        path: str,
        document: dict[str, Any] | None = None,
        *,
        expect_html: bool = False,
        timeout: float | None = None,
    ) -> tuple[dict[str, Any], bytes]:
        if document is not None:
            # In place: a page link and a wait built from the request read the whole values.
            whole_references(document, self.workspace)
        connection = self.connection
        data = None if document is None else request_body(document)
        headers = {
            "Content-Type": "application/json",
            CLIENT_HEADER: connection.token,
            WORKSPACE_HEADER: connection.workspace_key,
            INSTANCE_HEADER: connection.instance,
            # The agent session this command runs in and the goal it names (OP13).
            **agent_provenance_headers(cli_invocation.environment(), self.goal),
            LANGUAGE_HEADER: ANSWER_LANGUAGE.get(),
            **_asks_for_words(),
        }
        if self.sender is not None:
            headers[AGENT_VENDOR_HEADER], headers[AGENT_SESSION_HEADER] = self.sender
        if LEAD_STEP.get():
            headers[LEAD_STEP_HEADER] = "1"
        if (
            READ_VIEW.get()[0] == "summary"
            and document is not None
            and document.get("operation") == "ANALYST_READS_SET"
        ):
            headers[ANALYST_DISPATCH_HEADER] = "1"
        if document is not None and document.get("operation") in {
            "GOAL_OPEN",
            "ROAD_RUN",
            "AGENT_BUNDLE_PREPARE",
            "DATA_FETCH",
            "DATA_TAKE",
            *FIGURES,
        }:
            from alphalattice.interface.local_application.plain_agents import (  # lazy: a few
                session_reads_only,
            )

            if session_reads_only(cli_invocation.environment()):
                headers[READS_ONLY_HEADER] = "1"
        # The recorded loopback port itself: no configured proxy is consulted, and a redirect
        # is an answer, never followed.
        port = urlsplit(connection.url).port
        named = document or {}
        operation = str(named.get("operation", ""))
        if timeout is None:
            wait = self.timeout
        else:  # a whole store's work is waited for past what one request usually may take
            wait = max(0.0, timeout if operation in STORE_WORK else min(self.timeout, timeout))
        wait = cli_invocation.time_left(wait)
        deadline = time.monotonic() + wait
        exchange = loopback_connection(port, wait, deadline)
        progress = None
        if not _ROAD_REQUEST.get() and (
            operation in {"PLAN", "RUN", "EXPERIMENT_PROMOTE"}
            or operation.endswith(("_PLAN", "_RUN", "_CONFIRM"))
        ):
            try:
                started = time.perf_counter()
                detail = worded(
                    "Validating the study declaration, input bindings and retained evidence."
                    if operation.startswith("EXPERIMENT_")
                    else "Validating the request and its owner's prerequisites."
                )
                allowance = _PRINT.get()  # the timer's thread writes within the command's print
                progress = Timer(
                    5.0,
                    lambda: _write_progress(
                        {
                            "operation": operation,
                            "task_id": named.get("task_id"),
                            "status": "VALIDATING",
                            "detail": detail,
                            "elapsed_seconds": round(time.perf_counter() - started, 3),
                        },
                        allowance,
                    ),
                )
                progress.daemon = True
                progress.start()
            except (RuntimeError, OSError):
                progress = None
        sent = _SENT_WORK.get() if data is not None and operation not in READ_OPERATIONS else None
        try:
            exchange.request("GET" if data is None else "POST", path, body=data, headers=headers)
            if sent is not None and sent.latest is None:
                sent.latest = {}
            response = exchange.getresponse()
            status_code = response.status
            purpose = response.getheader(WORKSPACE_PURPOSE_HEADER)
            if purpose == "RESEARCH" or purpose == "TRYOUT":
                self.workspace_purpose = cast(WorkspacePurpose, purpose)
            raw = response.read()
        except ConnectionRefusedError as error:
            # Nothing listens on the recorded port: the request never reached a Host.
            raise LocalResearchClientError("local_client.service_not_running") from error
        except (TimeoutError, OSError, http.client.HTTPException) as error:
            lost = LocalResearchClientError(
                delivery_loss(self.workspace, instance=connection.instance)
            )
            lost.transport_request, lost.transport_timeout = document, wait
            raise lost from error
        finally:
            if progress is not None:
                progress.cancel()
                progress.join(timeout=max(0.0, deadline - time.monotonic()))
            exchange.close()
        if expect_html and status_code < 300:
            if response.headers.get_content_type() != "text/html":
                raise LocalResearchClientError("local_client.response_not_html")
            try:
                return {"html": raw.decode("utf-8")}, raw
            except UnicodeDecodeError as error:
                raise LocalResearchClientError("local_client.response_not_html") from error
        try:
            body = json.loads(raw)
        except (ValueError, UnicodeDecodeError) as error:
            raise LocalResearchClientError("local_client.response_not_json") from error
        if not isinstance(body, dict):
            raise LocalResearchClientError("local_client.response_not_object")
        if status_code >= 300 and not body.get("refused") and body.get("status") != "REFUSED":
            raise LocalResearchClientError(f"local_client.http_refused:{status_code}")
        if sent is not None and not refused(body):
            task = body.get("task_id")
            if isinstance(task, str):
                sent.latest = {"task_id": task}
        if _taken_beside(body):
            raw = json.dumps(body, sort_keys=True).encode("utf-8")
        return body, raw

    def report_html(self, result_hash: str) -> tuple[dict[str, Any], bytes]:
        """Read the owner's sealed page, using the same confined local transport."""
        named = {"result_hash": result_hash}
        whole_references(named, self.workspace)
        result_hash = named["result_hash"]
        body, raw = self._exchange(
            "/api/client/report?" + urlencode({"result_hash": result_hash}), expect_html=True
        )
        return {**body, "result_hash": result_hash}, raw


def _asks_for_words() -> dict[str, str]:
    """The header by which a command asks for what the person said of finished work, until one of
    its answers brought some: however many requests it makes, it prints one answer's."""
    return {PERSON_WORDS_HEADER: "1"} if PERSON_WORDS.get() == {} else {}


def _taken_beside(body: dict[str, Any]) -> bool:
    """Take out of an answer what the Host told this command's session with it, which the CLI prints
    beside it; a durable answer file gets only the owner's record. True where there was any."""
    offer, review = body.get("workbench"), body.get("person_review")
    offered = WORKBENCH_OFFER.get() is not None and isinstance(offer, dict)
    if offered:
        WORKBENCH_OFFER.set(body.pop("workbench"))
    if PERSON_WORDS.get() is None or not isinstance(review, dict):
        return offered
    PERSON_WORDS.set(body.pop("person_review"))
    return True


_STDIN_BYTES = 4 * 1024 * 1024 + 1
"""The most of standard input a command reads: one byte past the largest document it takes."""
_STDIN_READ: list[tuple[object, bytes]] = []
"""Standard input as read, by its stream: a command that reads its `-` document twice (to
choose its operation, then to continue from it) reads the same bytes."""


def lead_readings(
    project: Path,
    environ: Mapping[str, str],
    *,
    workspace: Path | None = None,
    goal: str | None = None,
) -> list[dict[str, object]]:
    """Read bound-session usage at take/submit milestones.

    Read the bound session and its recorded children.
    Disabled bindings stay off; only their lead reads.
    Commands never wait for a reading.

    Args:
        project: Session-binding project.
        environ: Calling session's environment.
        workspace: Must match the binding.
        goal: Resolved by Host provenance.

    Returns:
        Aggregate receipt; none if disabled or not the lead.
    """
    from alphalattice.interface.local_application.native_bridge import session_binding

    session = agent_session(environ)
    if session is None or AGENT_HOSTS[session[0]].usage_channel is None:
        return []
    workspace = workspace and workspace.resolve()  # the Host takes no relative binding folder
    # The project's binding, else the one the Host kept in the workspace (sandboxed).
    found = session_binding(project, workspace, session)
    if found is None:
        return []
    project, binding = found
    if binding.usage == "OFF":
        return []
    # The session as every reader of it reads it: an agent inside another names none.
    if agent_session(environ) != (binding.host, binding.session_id):
        return []
    if workspace is not None and workspace != binding.workspace.resolve():
        return [{"status": "UNAVAILABLE", "reason": "native_bridge.workspace_mismatch"}]

    return [
        LocalResearchClient(binding.workspace, timeout=2.0, goal=goal).publish_native_event(
            project, {"source": "native_usage_read"}
        )
    ]


def _retained_stdin() -> bytes | None:
    """Find the input held for the current invocation's stream."""
    return next((payload for seen, payload in _STDIN_READ if seen is sys.stdin), None)


def consumed_stdin() -> str | None:
    """Return the caller's already read UTF-8 input without touching the stream again."""
    payload = _retained_stdin()
    if payload is not None and len(payload) < _STDIN_BYTES:
        with suppress(UnicodeError):
            return payload.decode("utf-8")
    return None


def _stdin() -> bytes:
    if (payload := _retained_stdin()) is not None:
        return payload
    stream = sys.stdin
    payload = stream.buffer.read(_STDIN_BYTES)
    _STDIN_READ.append((stream, payload))
    return payload


def _sealed_answer_payload(path: Path, handle: BinaryIO, size: int, digest: str) -> bytes:
    """Return the exact bytes proved against the issued result's file seal."""
    from alphalattice.control.workspace_runtime.verified_facts import (  # lazy: sealed reads
        full_content_proof,
        verified_file_digest,
    )

    if os.fstat(handle.fileno()).st_size != size:
        raise LocalResearchClientError("local_client.saved_answer_invalid")
    kept: list[bytes] = []
    with full_content_proof():
        observed = verified_file_digest(path, handle=handle, kept=kept)
    (payload,) = kept
    if observed != digest or len(payload) != size:
        raise LocalResearchClientError("local_client.saved_answer_invalid")
    return payload


def _document_read(
    path: Path, limit: int, *, expected_digest: str | None = None
) -> tuple[bytes, str]:
    """Read a bounded UTF-8 document, keeping both its bytes and its normalized text."""
    try:
        if expected_digest is not None:
            with path.open("rb") as source:
                payload = _sealed_answer_payload(path, source, limit, expected_digest)
        elif path == Path("-"):
            payload = _stdin()[: limit + 1]
        else:
            with path.open("rb") as source:
                payload = source.read(limit + 1)
        if len(payload) > limit:
            failure = LocalResearchClientError("local_client.document_too_large")
            # Its size and the bound, so the next document can fit.
            failure.document_size = {
                "bytes": None if path == Path("-") else path.stat().st_size,
                "limit_bytes": limit,
            }
            raise failure
        # Preserve the former read_text() universal-newline behavior on Windows.
        return payload, payload.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    except LocalResearchClientError:
        raise
    except FileNotFoundError as error:
        # A path with no file is not a document of the wrong shape: name the path.
        failure = LocalResearchClientError("local_client.document_missing")
        failure.document_location = {"file": str(path), "expected": "an existing file"}
        raise failure from error
    except (ValueError, OSError) as error:
        failure = LocalResearchClientError("local_client.document_unreadable")
        failure.document_location = {"file": str(path), "expected": "a readable UTF-8 file"}
        raise failure from error


def _text(path: Path, *, limit: int = MAXIMUM_REQUEST_BODY_BYTES) -> str:
    """Read a bounded UTF-8 document as normalized text."""
    return _document_read(path, limit)[1]


def _yaml_value(path: Path, expected: str, *, text: str | None = None) -> Any:
    """A file read by the one declaration loader, its syntax errors located."""
    from alphalattice.protocols.research_authoring.selection import (  # lazy: read declarations
        load_safe_yaml_document,
        yaml,
    )

    try:
        return load_safe_yaml_document(_text(path) if text is None else text)
    except LocalResearchClientError:
        raise
    except yaml.YAMLError as error:
        failure = LocalResearchClientError("local_client.document_unreadable")
        mark = getattr(error, "problem_mark", None)
        if mark is not None:
            failure.document_location = {
                "line": mark.line + 1,
                "column": mark.column + 1,
                "expected": expected,
            }
        raise failure from error
    except (ValueError, OSError) as error:
        raise LocalResearchClientError("local_client.document_unreadable") from error


def _document(path: Path) -> dict[str, Any]:
    # Read once: standard input cannot be read a second time.
    text = _text(path)
    if not text.strip():
        # Nothing was written into it: an empty file is not a document of another shape.
        failure = LocalResearchClientError("local_client.document_empty")
        failure.document_location = {"file": path.name, "expected": "a safe YAML mapping"}
        raise failure
    document = _yaml_value(path, "a safe YAML mapping", text=text)
    if not isinstance(document, dict):
        failure = LocalResearchClientError("local_client.document_not_mapping")
        read = "a list" if isinstance(document, list) else "one value, as a line of text is"
        failure.document_location = {
            "file": path.name,
            "read": read,
            "expected": "a safe YAML mapping",
        }
        raise failure
    return document


def _listed(path: Path) -> list[Any]:
    """A list field's file, a YAML or JSON list."""

    document = _yaml_value(path, "a safe YAML list")
    if not isinstance(document, list):
        raise LocalResearchClientError("local_client.document_not_list")
    return document


def _response_document(path: Path) -> dict[str, Any]:
    """Read saved JSON/YAML; continuation parts must be whole, with refusal offers retained."""
    from alphalattice.protocols.research_authoring.selection import (  # lazy: read YAML responses
        load_safe_yaml_document,
        yaml,
    )

    text = _text(path, limit=4 * 1024 * 1024)
    try:
        try:
            result = json.loads(text)
        except ValueError:
            result = load_safe_yaml_document(text)
        value = result.get("data", result)
        if value is None and offered_requests(result):
            value = result
        if not isinstance(value, dict):
            raise ValueError("not an operation response")
    except (ValueError, AttributeError, yaml.YAMLError) as error:
        raise LocalResearchClientError("local_client.response_reference_invalid") from error
    if result.get("representation") == "alphalattice.read-summary.v1":
        raise LocalResearchClientError(
            "local_client.compact_reference_requires_full_response:answer"
        )
    return value


def _cut(value: Any) -> bool:
    """Whether a compact display left out part of ``value`` (its ``_omitted`` markers)."""
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            if "_omitted" in item or "_omitted_keys" in item:
                return True
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return False


def _whole(value: Any, part: str) -> Any:
    """A part a continuation reads, refused when a compact display cut it."""
    if _cut(value):
        raise LocalResearchClientError(
            "local_client.compact_reference_requires_full_response:" + part
        )
    return value


BOOK_SELECTORS: Final = frozenset(
    {
        "result_hash",
        "handoff_hash",
        "update_task_id",
        "update_publication_hash",
        "experiment_task_id",
        "experiment_receipt_hash",
    }
)
"""The fields that name a book for its Evidence and review."""

_BOOK_CONTEXT: Final = frozenset({"position_basis", "portfolio_session"})
"""What travels with a book's selector: its position basis and its session."""


def _offered_book(offered: dict[str, dict[str, Any]], allowed: frozenset[str]) -> dict[str, Any]:
    """Use the answer's bound book.
    Offers bind Evidence/review; other operations inherit it, never the default.
    Refuse two books.
    """
    books = {
        tuple(sorted((k, v) for k, v in request.items() if k in BOOK_SELECTORS | _BOOK_CONTEXT))
        for request in offered.values()
        if isinstance(request, dict) and BOOK_SELECTORS & set(request)
    }
    if len(books) > 1:
        raise LocalResearchClientError("local_client.answer_names_two_books")
    return {k: v for k, v in next(iter(books), ()) if k in allowed}


LOCATORS: Final[dict[str, tuple[str, ...]]] = {
    "task_id": ("task_id", "publication_task_id", "prepared_task_id"),
    "goal_id": ("goal_id",),
    "experiment_plan_hash": ("experiment_plan_hash", "plan_hash"),
    "feature_plan_hash": ("feature_plan_hash", "plan_hash"),
    "feature_factor_id": ("feature_factor_id", "factor_id"),
    "evidence_unit_id": ("evidence_unit_id", "prepared_unit_id"),
}
"""Where an answer names the instance a request field selects when not under the field's own
name: a published or prepared Task, a plan, a factor, a prepared unit."""


def _located(answer: dict[str, Any], *keys: str) -> str:
    """Answer locators precede named_read's.
    The Host revalidates authority.
    """
    kept = answer.get("read_request")
    for source in (answer, kept if isinstance(kept, dict) else {}):
        for key in keys:
            if isinstance(source.get(key), str) and source[key]:
                return str(source[key])
    raise LocalResearchClientError("local_client.response_reference_missing:" + ",".join(keys))


HELD_BUNDLE: Final = "agent_bundle.directory_holds_another_bundle"
"""The Host's refusal of a bundle directory that already holds an earlier bundle."""
RETRY_FOLDER: Final = re.compile(r"retry-[0-9]+")
"""A later attempt's bundle folder inside a CRO bundle's own (_cro_bundle)."""
_BUNDLE_CARD_LINE: Final = re.compile(
    rb"\ARead `\.alphalattice/user/cards/alphalattice_[a-z_]+\.md` once for the person's method\. "
    + "请读一次本人的方法。\n".encode()
)
_ROUTE_PROGRAM: Final = re.compile(
    r"`[^`\n]+(?= (?:bundle submit|committee submit|committee wait) --)"
)
"""The program a bundle's own command names, up to its action: a release that uv starts stands in
another folder at every start, so the same bundle names it otherwise after a restart."""
_STAGED: Final = re.compile(r"\..+\.[0-9a-f]{32}\.tmp")
"""A file a stopped write left beside the one it was to become."""


def _own_index(actual: bytes, text: str) -> bool:
    """Whether a README is this bundle's own: alike but for where the program stood, whole or as
    far as a stopped write of it came."""
    with suppress(UnicodeDecodeError):
        # Read so that a last character cut in its middle is left out, and any other bad byte told.
        read = codecs.getincrementaldecoder("utf-8")().decode(actual)
        kept = _ROUTE_PROGRAM.sub("`alphalattice", read)
        return _ROUTE_PROGRAM.sub("`alphalattice", text).startswith(kept)
    return False


def _index_words(index: bytes) -> bytes:
    """A README without what its place put in it: the person's card, and where the program stood."""
    bare = _BUNDLE_CARD_LINE.sub(b"", index, count=1).decode("utf-8", "surrogateescape")
    return _ROUTE_PROGRAM.sub("`alphalattice", bare).encode("utf-8", "surrogateescape")


def _file_mark(name: str, content: bytes) -> str:
    """What a folder's marker keeps of a file written into it."""
    return blake3_digest(_index_words(content) if name == "README.md" else content)


def _folder_marker(place: _Place, files: Mapping[str, str], read_through: object) -> str:
    """The marker of a bundle's folder, written last: its workspace, the release and the binding
    it was written for, and what each file said, so that a release which words them otherwise
    knows them for its own."""
    marks = {name: _file_mark(name, text.encode("utf-8")) for name, text in files.items()}
    held = {"workspace": str(place.workspace), "release": place.release, "binding": place.binding}
    return json.dumps(held | {"files": marks, "read_through": read_through}) + "\n"


def _in_the_way(path: Path) -> LocalResearchClientError:
    """The refusal of a bundle's folder for what stands in it, named."""
    refusal = LocalResearchClientError("local_client.bundle_directory_exists")
    refusal.document_location = {"file": str(path), "expected": "this review's own file"}
    return refusal


class _Place(NamedTuple):
    """Whose folder a bundle's is: its workspace, and what tells this step's folder of another
    release from another bundle's."""

    workspace: Path
    release: str
    binding: str | None
    """The digest of what the Host bound the folder to; None where it holds no record of it."""


class _Standing(NamedTuple):
    """What of a bundle already stands in its folder."""

    kept: frozenset[str] = frozenset()
    previous: tuple[bytes, Any] | None = None
    """An index in an earlier spelling the Host names, with its read limit."""
    readme: bytes | None = None
    own: Mapping[str, bytes] = MappingProxyType({})
    """Every file as its marker knows it, where an earlier release worded one otherwise."""
    read_through: Any = None
    """How far `own`'s index is read."""


def _marked(path: Path | None, value: str | None) -> dict[str, Any]:
    """What a folder's marker keeps, where it names the workspace this step writes for."""
    if path is None or value is None or not path.is_file():
        return {}
    with suppress(ValueError):  # no JSON, or bytes that are no text
        held = json.loads(path.read_bytes())
        whole = isinstance(held, dict) and isinstance(held.get("files", {}), dict)
        if whole and held.get("workspace") == json.loads(value)["workspace"]:
            return dict(held)
    raise _in_the_way(path)


def _bundle_output(
    directory: Path,
    expected: Mapping[str, str | None],
    *,
    retries: bool = False,
    previous: Sequence[Mapping[str, Any]] = (),
) -> _Standing:
    """Reuse matching output; refuse other files by name. Only a CRO bundle's own folder, continued
    (`retries`, _cro_bundle), passes the real `retry-N` folders a retried review keeps inside it.
    An index in an earlier spelling the Host names (`previous`) is kept, with its read limit; one
    of this bundle that names the program elsewhere, or that a stopped write left short, is told
    as it stands, for its writer to put right. A file that says what the folder's own marker keeps
    of it is this step's, whatever this release would write there."""
    try:
        if not directory.exists():
            return _Standing()
        if not directory.is_dir():
            raise _in_the_way(directory)
        kept = {path.name: path for path in directory.iterdir() if not _STAGED.fullmatch(path.name)}
        # Written last: a folder without it is a stopped write's where each file is the bundle's
        # own, and a collection, whose files are not read here, is nobody's.
        unmarked = BUNDLE_WORKSPACE in expected and BUNDLE_WORKSPACE not in kept
        if kept and unmarked and None in expected.values():
            raise _in_the_way(next(iter(kept.values())))
        from alphalattice.control.workspace_runtime.verified_facts import (  # lazy: I/O
            verified_bytes,
        )

        marker = _marked(kept.get(BUNDLE_WORKSPACE), expected.get(BUNDLE_WORKSPACE))
        # Only another release words the same binding otherwise: this one's other text is other
        # evidence, and is judged byte for byte.
        ours = json.loads(expected.get(BUNDLE_WORKSPACE) or "{}")
        same = marker.get("binding") is not None and marker["binding"] == ours.get("binding")
        reworded_by = same and marker.get("release") != ours.get("release")
        marks: Mapping[str, str] = marker.get("files", {}) if reworded_by else {}
        previous_index = standing = None
        own, reworded = dict[str, bytes](), False
        for name, path in kept.items():
            if path.is_symlink() or path.is_junction():
                raise _in_the_way(path)
            if retries and RETRY_FOLDER.fullmatch(name) and path.is_dir():
                continue  # a later attempt's bundle, kept inside this one by a retried CRO review
            if marker and name == BUNDLE_WORKSPACE:
                continue
            value = expected.get(name)
            mutable = name in {"answer.json", "message.yaml"} and "README.md" in expected
            if name in marks and path.is_file():
                actual, _ = verified_bytes(path)
                if _file_mark(name, actual) != marks[name]:
                    raise _in_the_way(path)
                own[name] = actual
                standing = actual if name == "README.md" else standing
                reworded |= value is None or marks[name] != _file_mark(name, value.encode("utf-8"))
                continue
            if value is None:
                valid = path.is_file() if mutable else path.is_dir()
            elif path.is_file():
                actual, digest = verified_bytes(path)
                valid = actual == value.encode("utf-8")
                standing = actual if name == "README.md" else standing
                if not valid and name == "README.md" and previous:
                    bare = _BUNDLE_CARD_LINE.sub(b"", actual, count=1)
                    if bare != actual:
                        digest = blake3_digest(bare)
                    limits = {proof["digest"]: proof["read_through"] for proof in previous}
                    if digest in limits:
                        previous_index, valid = (actual, limits[digest]), True
                    else:
                        valid = _own_index(bare, value)
            else:
                valid = False
            if not (name in expected or mutable) or not valid:
                raise _in_the_way(path)
        if reworded and (gone := next((name for name in marks if name not in own), None)):
            raise _in_the_way(directory / gone)  # this release writes no file of that wording
        return _Standing(
            frozenset(kept),
            previous_index,
            standing,
            {name: own[name] for name in marks} if reworded else {},
            marker.get("read_through"),
        )
    except OSError as error:
        raise LocalResearchClientError("local_client.bundle_write_refused") from error


def _bundle_binding(
    workspace: Path,
    directory: Path,
    *,
    origin: Path | None = None,
    reference: str | None = None,
) -> AgentBundleRecord | None:
    """Read the selected workspace's exact or relocated bundle slot."""
    from alphalattice.evidence.alternative_evidence.publication.artifacts import (  # lazy: slot
        AlternativeEvidenceArtifactStore,
    )
    from alphalattice.protocols.actor_execution.bundles import (  # lazy: slot read
        BUNDLE_CATEGORY,
        AgentBundleRecord,
        bundle_slot,
        relocated_agent_bundle,
    )

    store = AlternativeEvidenceArtifactStore(workspace / "runtime" / "artifacts")

    def read_slot(slot: str) -> AgentBundleRecord:
        return store.load(BUNDLE_CATEGORY, slot, AgentBundleRecord)

    try:
        if reference is not None:
            return read_slot(reference)
        origin = origin if origin is not None else bundle_workspace_location(directory)
        if origin is not None and resolved_path(origin) != resolved_path(workspace):
            return relocated_agent_bundle(directory, workspace, read_slot, origin=origin)
        return read_slot(bundle_slot(str(directory.resolve())))
    except FileNotFoundError:
        return None


def _bundle_place(directory: Path, workspace: Path | None, reference: object) -> _Place | None:
    """The place of a bundle's folder; a reopened one keeps its locator when the Host prepared
    its own sealed binding."""
    if workspace is None:
        return None

    from alphalattice.capabilities.domain_contracts.environment import (  # lazy: bundles only
        package_versions,
    )

    ((_, release),) = package_versions(("alphalattice",))
    bound = (
        _bundle_binding(workspace, directory, reference=reference)
        if isinstance(reference, str)
        else None
    )
    if bound is None:
        return _Place(workspace.resolve(), release, None)

    from alphalattice.protocols.actor_execution.bundles import bundle_origin  # lazy: relocation

    origin = bundle_origin(directory, workspace, bound.bundle_directory)
    held = bound.model_dump_json(include={"role", "submission"}).encode("utf-8")
    return _Place((origin or workspace).resolve(), release, blake3_digest(held))


def _bundle_personal_card(body: Mapping[str, Any]) -> Path | None:
    """The optional method in the invoking project, by the bundle's shipped role."""
    role = body.get("agent_role")
    if not isinstance(role, str) or role not in {
        "ALPHA",
        "ANALYST",
        "CRO",
        "DATA",
        "FACTOR",
        "PORTFOLIO",
        "RISK",
    }:
        return None
    name = body.get("agent_type") or (
        "alphalattice_evidence_analyst" if role == "ANALYST" else f"alphalattice_{role.lower()}"
    )
    if not isinstance(name, str) or not re.fullmatch(r"alphalattice_[a-z_]+", name):
        return None
    card = Path(".alphalattice/user/cards") / f"{name}.md"
    return card if (cli_invocation.cwd() / card).is_file() else None


def _replace_bundle_index(path: Path, admitted: bytes, updated: bytes) -> None:
    """Replace a verified README atomically if its admitted bytes still stand."""
    from alphalattice.control.workspace_runtime.verified_facts import (  # lazy: file placement
        record_sealed_file,
    )

    def check_index() -> None:
        if path.is_symlink() or path.is_junction() or path.read_bytes() != admitted:
            raise _in_the_way(path)

    staged = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        seal = seal_bytes(staged, updated)
        replace_with_retry(staged, path, before_replace=check_index)
        record_sealed_file(path, seal, durable=False)
    finally:
        staged.unlink(missing_ok=True)


def _write_bundle(
    directory: Path,
    body: dict[str, Any],
    workspace: Path | None = None,
    *,
    prefix: tuple[str, ...],
    retries: bool = False,
) -> dict[str, Any]:
    """Write/continue a bundle; return sizes, answer and scoped submit."""
    files = body.get("files")
    if not isinstance(files, list) or not files:
        raise LocalResearchClientError("local_client.bundle_response_invalid")
    output = {str(item.get("name", "")): item.get("text") for item in files}
    if any(not n or Path(n).name != n or not isinstance(t, str) for n, t in output.items()):
        raise LocalResearchClientError("local_client.bundle_response_invalid")
    place = _bundle_place(directory, workspace, body.get("bundle_reference"))
    previous = body.get("previous_indexes") or () if workspace is not None else ()
    limit = body.get("read_through")
    if "README.md" in output:
        digest = blake3_digest(output["README.md"].encode())
        previous = (
            *previous,
            {"digest": digest, "read_through": limit},
        )
    expected: dict[str, str] = dict(output)
    if place is not None:
        expected[BUNDLE_WORKSPACE] = _folder_marker(place, output, limit)
    try:
        stands = _bundle_output(directory, expected, retries=retries, previous=previous)
        kept, standing = stands.kept, stands.readme
        if "README.md" in output:
            index, limit = stands.previous or (output["README.md"].encode(), limit)
            if stands.own:  # as an earlier release worded it, with the program where it is now
                now = _ROUTE_PROGRAM.search(output["README.md"])
                output = {name: text.decode("utf-8") for name, text in stands.own.items()}
                words = output["README.md"]
                if now is not None:
                    words = _ROUTE_PROGRAM.sub(lambda _: now[0], words)
                index, limit = words.encode(), stands.read_through
                expected = {}
            text = _BUNDLE_CARD_LINE.sub(b"", index, count=1).decode()
            if place is not None:  # its index as it stands, whichever spelling that is
                said = {**output, "README.md": text}
                expected[BUNDLE_WORKSPACE] = _folder_marker(place, said, limit)
            if (card := _bundle_personal_card(body)) is not None:
                text = (
                    f"Read `{card.as_posix()}` once for the person's method. 请读一次本人的方法。\n"
                    + text
                )
                if limit is not None:
                    limit += 1
            output["README.md"] = expected["README.md"] = text
            if standing is not None and (updated := text.encode()) != standing:
                _replace_bundle_index(directory / "README.md", standing, updated)
        directory.mkdir(parents=True, exist_ok=True)
        with ExitStack() as staged:
            for name, text in expected.items():
                if name in kept:
                    continue
                target = directory / name
                with target.open("x", encoding="utf-8", newline="\n") as stream:
                    staged.callback(target.unlink, missing_ok=True)
                    stream.write(text)
            staged.pop_all()
    except OSError as error:
        raise LocalResearchClientError("local_client.bundle_write_refused") from error
    answer = directory / "answer.json"
    # Preserve the caller's workspace and Goal arguments.
    width = prefix.index("--workspace") if "--workspace" in prefix else len(prefix)
    arguments = [
        *prefix[width:],
        "bundle",
        "submit",
        "--dir",
        str(directory),
        "--file",
        str(answer),
    ]
    command = bundle_command([*prefix[:width], *arguments], cwd=cli_invocation.cwd())
    view = {
        key: value
        for key, value in body.items()
        if key not in {"files", "previous_indexes", "read_through"}
    }
    if limit is not None:
        view["read_through"] = limit
    return {
        **view,
        "files": [
            {"name": n, "lines": t.count("\n"), "bytes": len(t.encode("utf-8"))}
            for n, t in output.items()
        ],
        "answer_file": str(answer),
        "submit_arguments": arguments,
        **({} if command is None else {"submit_command": command}),
    }


def _bundle_directory(document: dict[str, Any], *, collection: Path | None = None) -> Path | None:
    """Resolve output; preflight before contacting the Host. A folder in a review's own marked
    `collection` is judged once the Host has given its files: a stopped write left no marker."""
    operation, value = document.get("operation"), document.get("bundle_directory")
    if operation not in {"AGENT_BUNDLE_PREPARE", "AGENT_ANSWER_SUBMIT"} or not isinstance(
        value, str
    ):
        return None
    directory = Path(value).resolve()
    ours = collection is not None and (collection / BUNDLE_WORKSPACE).is_file()
    marked = ours or (directory / BUNDLE_WORKSPACE).is_file()
    if operation == "AGENT_BUNDLE_PREPARE" and not marked:
        _bundle_output(directory, {})
    document["bundle_directory"] = str(directory)
    return directory


def _request_fields(
    template: dict[str, Any], supplied: dict[str, Any], path: str = ""
) -> dict[str, Any]:
    """Fill choices without replacing bound references.
    The owner's None or absent field is open.
    """
    operation = template.get("operation") if not path else None
    result = cli_contract.reconcile_sql(operation, dict(template))
    supplied = cli_contract.reconcile_sql(operation, supplied)
    for key, value in supplied.items():
        field = f"{path}.{key}" if path else str(key)
        if key in result and result[key] is not None:
            if isinstance(result[key], dict) and isinstance(value, dict):
                result[key] = _request_fields(result[key], value, field)
            elif one_reference(str(key), result[key], value):
                result[key] = max(result[key], value, key=len)  # the whole spelling
            elif result[key] != value:
                raise LocalResearchClientError("local_client.bound_reference_override:" + field)
        else:
            result[key] = value
    return result


def one_reference(key: str, bound: object, given: object) -> bool:
    """Whether two spellings name one reference: a whole value and the beginning the compact
    view shows of it, in a field the contract types as a hash or an id."""
    if key not in command_table()["references"] or not (
        isinstance(bound, str) and isinstance(given, str)
    ):
        return False
    return _shown_as(bound, given)


def _shown_as(left: str, right: str) -> bool:
    """Whether one value is the other's whole and the other its shown beginning."""
    short, whole = sorted((left, right), key=len)
    return (
        short != whole
        and _SHORT_REFERENCE.fullmatch(short) is not None
        and WHOLE_REFERENCE.fullmatch(whole) is not None
        and whole.startswith(short)
    )


def _document_value(field: str, given: str) -> object:
    """Read --file: text fields keep text; others parse YAML/JSON.
    `-` reads stdin; inline JSON is a document, as next_commands prints it."""
    if given.lstrip().startswith(("{", "[")):
        try:
            return json.loads(given)
        except ValueError as error:
            raise LocalResearchClientError("local_client.document_unreadable") from error
    path = Path(given)
    if set(command_table()["types"].get(field, ())) == {"string"}:
        return _text(path)
    return _document(path)


def document_field(documents: list[str], given: str) -> tuple[str, object]:
    """Return a registered field and its declaration.

    `documents` follows registry order; `given` is a path, stdin or inline JSON.
    Paths fill the first field; inline JSON fills the first matching kind.
    Thus a printed --file JSON continues the request it came from.
    """
    value = _document_value(documents[0], given)
    if isinstance(value, dict | list):
        kind = "object" if isinstance(value, dict) else "array"
        return next(
            (name for name in documents if kind in set(command_table()["types"].get(name, ()))),
            documents[0],
        ), value
    return documents[0], value


def _next_request(args: argparse.Namespace) -> dict[str, Any]:
    return _complete_next_request(args, _next_request_template(args))


def _next_request_template(args: argparse.Namespace) -> dict[str, Any]:
    """Read the offered request and its routing fields without opening choices."""
    primary_file = getattr(args, "primary_file", None)
    if (
        sum(
            path is not None and str(path) == "-"
            for path in (args.from_response, args.file, primary_file)
        )
        > 1
    ):
        raise LocalResearchClientError("local_client.document_multiple_stdin_sources")
    if args.from_response is None:
        if args.action is not None or args.file is None:
            raise LocalResearchClientError(
                "local_client.request_file_or_selected_response_required"
            )
        return _document(args.file)
    bundle = _response_document(args.from_response)
    offered = offered_requests(bundle)
    action = args.action
    if action not in offered and action is not None:
        matches = [name for name in offered if name.startswith(action + ":")]
        if not matches and ":" in action:
            # `recovery:<task>` names one item whether its id is whole or shown short.
            head, _, item = action.partition(":")
            matches = [
                name
                for name in offered
                if name.partition(":")[0] == head and _shown_as(name.partition(":")[2], item)
            ]
        if len(matches) == 1:
            action = matches[0]
    if action not in offered:
        if not offered and isinstance(bundle.get("operation"), str):
            raise LocalResearchClientError("local_client.operation_document_has_no_next_request")
        if _cut(bundle):  # the request may be in a part the compact display left out
            _whole(bundle, "next_requests")
        raise LocalResearchClientError(
            "local_client.next_request_required:" + ",".join(sorted(offered))
        )
    template = _whole(offered[action], str(action))
    if not isinstance(template, dict) or not isinstance(template.get("operation"), str):
        raise LocalResearchClientError("local_client.next_request_invalid")
    return template


def _missing_next_choices(fields: Sequence[str]) -> LocalResearchClientError:
    return LocalResearchClientError("local_client.next_request_needs_choice:" + ",".join(fields))


def _complete_next_request(args: argparse.Namespace, template: dict[str, Any]) -> dict[str, Any]:
    """Read choices only after the offered request is routed."""
    if args.from_response is None:
        return template
    primary_file = getattr(args, "primary_file", None)
    fields = _document(args.file) if args.file else {}
    if primary_file is not None:
        table = command_table()
        allowed = table["fields"][template["operation"]]["allowed"]
        documents = [name for name in table["primary"] if name in allowed]
        if not documents:
            raise LocalResearchClientError(
                "local_client.operation_has_no_declaration_file:" + template["operation"]
            )
        field, value = document_field(documents, str(primary_file))
        if field in fields:
            raise LocalResearchClientError("local_client.field_given_twice:" + field)
        fields[field] = value
    return _chosen(_request_fields(template, fields))


def _cli_choices(request: dict[str, Any]) -> list[str]:
    """The relay binds its decision hash after the command's choices are known."""
    return [field for field in choices(request) if field != "person_confirmation.decision_hash"]


def _chosen(request: dict[str, Any], *, cli_binding: bool = False) -> dict[str, Any]:
    """The request, once every choice its owner left is given."""
    left = _cli_choices(request) if cli_binding else choices(request)
    if left:
        raise _missing_next_choices(left)
    return request


_DRAFT_STATUSES = frozenset(
    {"DRAFT_READY", "DRAFT_INCOMPLETE", "INPUT_COMPILER_PREFLIGHT_PASSED", "PORTFOLIO_DRAFT_READY"}
)
_DECLARATIONS = frozenset({"experiment_yaml", "experiment_document"})


def _controls(bundle: dict[str, Any]) -> bool:
    """Whether an answer is `study controls`': its declaration template and its input."""
    return (
        bundle.get("status") == "READY"
        and isinstance(bundle.get("template"), dict)
        and isinstance(bundle.get("input_binding_hash"), str)
    )


def continuation(
    operation: str, answer: Path, given: dict[str, Any], allowed: frozenset[str]
) -> dict[str, Any]:
    """Build an operation request from a saved answer and explicit fields (`continued`).

    Args:
        operation: The operation the command sends.
        answer: The saved answer `--from` names.
        given: The fields the command's flags give.
        allowed: The fields the operation takes.

    Returns:
        The request.
    """
    return continued(operation, _response_document(answer), given, allowed)


def continued(
    operation: str,
    bundle: dict[str, Any],
    given: dict[str, Any],
    allowed: frozenset[str],
    *,
    require_choices: bool = True,
) -> dict[str, Any]:
    """Continue the saved answer into an operation.

    `given` flags may fill only `allowed` fields.
    Draft plan_request keeps bound references.
    Explicit declarations replace the draft's.
    Otherwise plan the draft's own document.
    Controls preserve their input.
    Their template supplies a missing declaration.
    Next requests retain bound references.
    A preview's replan is such a request.
    Explicit declarations replace its offered spec.
    Other fields use their own names or LOCATORS.
    Task and Goal are the answer's target.
    Missing targets are refused.
    Flags naming other targets are refused.
    Other references may be overridden by flags.
    Thus saved reads keep their selection.
    Missing references, open choices and truncated parts refuse.
    """
    offered = offered_requests(bundle, operation)
    kept = bundle.get("read_request")
    # A saved read reads again as itself, its whole selection, before any next request the
    # answer offers for the same operation (a revision read again as the latest);
    # `--action` chooses a next request by name.
    again = isinstance(kept, dict) and kept.get("operation") == operation
    if operation == "REFLECTION_READ" and isinstance(kept, dict) and again:
        saved_fields = {name for name in allowed & kept.keys() if kept[name] is not None}
        if len(saved_fields) != 1:
            raise LocalResearchClientError("observation.question_scope_invalid")
        selector = next(iter(saved_fields))
        competing = sorted((allowed & given.keys()) - saved_fields)
        if competing:
            raise LocalResearchClientError("local_client.bound_reference_override:" + competing[0])
        return _request_fields({"operation": operation, selector: kept[selector]}, given)
    matches = [
        request
        for request in offered.values()
        if request.get("operation") == operation and not again
    ]
    if operation == "EXPERIMENT_PLAN":
        template = bundle.get("plan_request")
        status = bundle.get("status")
        draft_status = isinstance(status, str) and status in _DRAFT_STATUSES
        drafted = (
            draft_status and isinstance(template, dict) and template.get("operation") == operation
        )
        if not drafted and not matches and _controls(bundle):
            # A controls answer plans its declaration on its own input.
            # Its input and binding both: the input the controls named is not asked again.
            controlled = _request_fields(
                {
                    "operation": operation,
                    "input_binding_hash": bundle["input_binding_hash"],
                    **(
                        {"research_input_id": bundle["research_input_id"]}
                        if isinstance(bundle.get("research_input_id"), str)
                        else {}
                    ),
                },
                given,
            )
            if not _DECLARATIONS & set(controlled):
                controlled["experiment_document"] = _whole(bundle["template"], "template")
            return controlled
        if not drafted and not matches:
            if _cut(bundle):  # a draft's plan may be in a part the display left out
                _whole(bundle, "plan_request")
            if not draft_status:
                raise LocalResearchClientError(
                    "local_client.plan_source_unsupported:" + str(bundle.get("status", ""))
                )
            raise LocalResearchClientError(
                "local_client.continuation_bundle_invalid_export_fresh_draft"
            )
        if drafted:
            assert isinstance(template, dict)
            bound = _whole(template, "plan_request")
            if _DECLARATIONS & set(given):
                bound = {k: v for k, v in bound.items() if k not in _DECLARATIONS}
            plan = _request_fields(bound, given)
            if not _DECLARATIONS & set(plan):
                declaration = bundle.get("document", bundle.get("template"))
                if not isinstance(declaration, dict):
                    raise LocalResearchClientError(
                        "local_client.plan_file_or_draft_document_required"
                    )
                plan["experiment_document"] = _whole(declaration, "document")
            return plan
        if _DECLARATIONS & set(given):
            matches = [{k: v for k, v in m.items() if k not in _DECLARATIONS} for m in matches]
    if len(matches) > 1:
        raise LocalResearchClientError(
            "local_client.next_request_required:"
            + ",".join(sorted(n for n, r in offered.items() if r.get("operation") == operation))
        )
    if matches:
        bound = _request_fields(_whole(matches[0], operation), given)
        return _chosen(bound) if require_choices else bound
    document: dict[str, Any] = {"operation": operation}
    if "task_id" in allowed:
        # A saved answer's Task read follows the Task the answer started, as `--wait` does;
        # any other operation reads the answer's own Task.
        started = ("follow_task_id",) if operation == "STATUS" else ()
        try:
            document["task_id"] = _located(bundle, *started, *LOCATORS["task_id"])
        except LocalResearchClientError:
            # A receipt that started no Task names its subject's in the requests it offers:
            # the one Task they all name; none or two leave the refusal as it was.
            named = {
                request["task_id"]
                for request in offered.values()
                if isinstance(request, dict) and isinstance(request.get("task_id"), str)
            }
            # A read again as itself names no Task when its saved request named none and its
            # operation needs none: a readback saved before its first Task reads again.
            taskless = again and "task_id" not in command_table()["fields"][operation]["required"]
            if len(named) == 1:
                document["task_id"] = named.pop()
            elif named or not taskless:
                raise
    if "goal_id" in allowed and operation != "GOAL_OPEN":
        # The goal the file names, never the session's own by default: a file naming none is
        # refused (an opened goal's id is its own, never a file's).
        document["goal_id"] = _located(bundle, *LOCATORS["goal_id"])
    # The target never yields to a flag naming another (as `_request_fields` refuses it
    # for an offered request); every other reference the answer names fills what the flags
    # leave, so a read reads again from its own answer.
    request = _request_fields(document, given)
    if again:
        assert isinstance(kept, dict)
        # The same read again: its whole selection, as the CLI's copy kept it, fills what the
        # flags leave, a day or a page included; a write's text is the caller's to give
        # again, never a saved answer's (OP15).
        for name, value in kept.items():
            if name in allowed and name not in {"operation", "task_id", "goal_id"}:
                request.setdefault(name, value)
    if allowed & BOOK_SELECTORS and not BOOK_SELECTORS & set(request):
        # The book this answer's own requests select, bound as they bind it.
        for name, value in _offered_book(offered, allowed).items():
            request.setdefault(name, value)
    references = {name for name in allowed if reference_field(name)} | set(LOCATORS)
    for name in sorted((allowed & references) - {"task_id", "goal_id"}):
        keys = LOCATORS.get(name, (name,))
        found = [
            source[key]
            for source in (bundle, kept if isinstance(kept, dict) else {})
            for key in keys
            if isinstance(source.get(key), str) and source[key]
        ]
        if found:
            request.setdefault(name, found[0])
    required = set(command_table()["fields"][operation]["required"]) & references
    missing = sorted(name for name in required if not request.get(name))
    if missing and not again:
        raise LocalResearchClientError(
            "local_client.response_reference_missing:" + ",".join(missing)
        )
    # A new read from a saved answer must select that answer's subject. An unrelated
    # answer cannot silently reopen the workspace's default input/package.
    # A saved read of an unfiltered list keeps that explicit selection in read_request.
    selectors = (allowed & references) - ({"goal_id"} if operation == "GOAL_OPEN" else set())
    if selectors and not again and not any(request.get(name) for name in selectors):
        raise LocalResearchClientError(
            "local_client.response_reference_missing:" + ",".join(sorted(selectors))
        )
    return request


def output_replacement(
    path: Path | None,
    *,
    line: tuple[str, ...] = (),
    prefix: tuple[str, ...] | None = None,
    stdin: bool = False,
    sending: Callable[[], dict[str, Any]] = dict,
) -> bool:
    """A refusal can be replaced before Task admission, an incomplete goal close by its resend.

    `stdin` means the command's reader took its input stream (`reads_stdin`). `sending` reads the
    request this command sends, only where an incomplete close stands at `path`.
    """
    if path is None or not path.exists():
        return False
    if path.is_file() and not path.is_symlink() and not path.is_junction():
        with suppress(LocalResearchClientError):
            previous = _response_document(path)
            held = any(previous.get(key) for key in ("admission", *LOCATORS["task_id"]))
            if not (task_state(previous) or held):
                if refused(previous):
                    return True
                goal = previous.get("goal_id")
                if previous.get("status") == "INCOMPLETE" and goal and "missing" in previous:
                    sent = sending()
                    if (sent.get("operation"), str(sent.get("goal_id"))) == ("GOAL_SUBMIT", goal):
                        return True
    error = LocalResearchClientError("local_client.output_exists_choose_another_path")
    error.next_commands = output_retry(line, _next_output(path), prefix=prefix, stdin=stdin)
    raise error


def delivery_record(body: dict[str, Any]) -> dict[str, Any]:
    """Return the owner record without the delivery's person-facing presentation."""
    if "presentation" not in body:
        return body
    return {key: value for key, value in body.items() if key != "presentation"}


def _page(body: Mapping[str, Any]) -> object:
    """The page a person reads: the one in their language's names, where the answer has it."""
    return body.get("presentation", {}).get("html", body.get("html"))


_SAVED_LINE_BYTES = 2_000
"""What one line of a saved answer holds at most, unless one text alone is longer: a search over a
3.2 MB answer saved as a single line took an agent more than two minutes."""


def _saved_lines(value: Any, *, top: bool = True) -> str:
    """JSON over several lines: a line for each top-level part, and for each member of a part too
    long for one."""
    line = json.dumps(value, default=_json_value)
    if not (isinstance(value, dict | list) and value) or not (top or len(line) > _SAVED_LINE_BYTES):
        return line
    if isinstance(value, dict):
        parts = [
            f"{json.dumps(str(key))}: {_saved_lines(part, top=False)}"
            for key, part in value.items()
        ]
        return "{\n" + ",\n".join(parts) + "\n}"
    rows: list[str] = []
    for part in value:
        row = _saved_lines(part, top=False)
        # Numbers and words share a line; a record keeps its own.
        if rows and not isinstance(part, dict | list) and len(rows[-1]) < _SAVED_LINE_BYTES:
            rows[-1] += f", {row}"
        else:
            rows.append(row)
    return "[\n" + ",\n".join(rows) + "\n]"


def saved_answer_json(body: dict[str, Any]) -> bytes:
    """The full JSON answer, unwrapping an owner's verbatim JSON export when present."""
    if isinstance(value := body.get("json"), str):
        return value.encode("utf-8")
    return _saved_lines(delivery_record(body)).encode("utf-8")


_SAVED_SECTION_LINE_BYTES = 200_000


def saved_section_json(answer: dict[str, Any]) -> str:
    """Display an oversized selection as one JSON document with a short outline before its items."""
    displayed = display_answer(answer, default=_json_value)
    section = displayed.get("data")
    if not isinstance(section, dict) or "section" not in section:
        return printed_json(displayed, default=_json_value)
    value = section["value"]
    section_json = json.dumps(value, ensure_ascii=False, default=_json_value)
    size = len(section_json.encode("utf-8", errors="surrogatepass"))
    if size <= _SAVED_SECTION_LINE_BYTES:
        return printed_json(displayed, default=_json_value)

    outline: dict[str, object] = {"size_bytes": size}
    if isinstance(value, list):
        outline["items"] = len(value)
        items = (printed_json(item, default=_json_value) for item in value)
        value_json = "[\n" + ",\n".join(items) + "\n]"
    elif isinstance(value, dict):
        outline["sections"] = list(value)
        items = (
            f"{printed_json(key)}: {printed_json(item, default=_json_value)}"
            for key, item in value.items()
        )
        value_json = "{\n" + ",\n".join(items) + "\n}"
    else:
        value_json = printed_json(value, default=_json_value)

    header = printed_json(
        {key: item for key, item in displayed.items() if key != "data"}, default=_json_value
    )
    metadata = {key: item for key, item in section.items() if key != "value"}
    detail = printed_json({**metadata, "outline": outline}, default=_json_value)
    return header[:-1] + ',\n"data": ' + detail[:-1] + ',\n"value": ' + value_json + "\n}}"


def _save_output(path: Path, body: dict[str, Any], format: str, *, replace: bool = False) -> None:
    """Save full JSON/YAML or HTML; replace only refusal retries or this admission's successor."""
    if format == "json":
        payload = saved_answer_json(body)
    elif format == "yaml":
        from alphalattice.protocols.research_authoring.selection import (  # lazy: write YAML
            dump_declaration,
        )

        # The answer JSON saves: an export's inner answer where it carries one as text, so
        # `--from` reads the same Task and next requests from either file.
        whole = (
            json.loads(body["json"])
            if isinstance(body.get("json"), str)
            else json.loads(json.dumps(delivery_record(body), default=_json_value))
        )
        payload = dump_declaration(whole).encode("utf-8")
    else:
        value = _page(body) if format == "html" else body.get(format)
        if not isinstance(value, str):
            raise LocalResearchClientError("local_client.output_format_unavailable:" + format)
        payload = value.encode("utf-8")
    _write_new(path, payload, replace=replace)


def report_page(
    workspace: Path, document: Mapping[str, Any], body: Mapping[str, Any], saved: Path | None = None
) -> dict[str, Any]:
    """The page of a dated delivery, or of an entry of the record (a completed goal is one), as a
    file of its own, which a person opens.

    It stands in the workspace's `output` folder by its holding day or the end of its id, whatever
    form the answer itself is kept in; ``saved`` is the file where the answer was kept as that page.
    The same page exported again is the file already there, and another page of the same takes the
    next number. A page that cannot be written leaves the export as it stands and names no file.
    """
    if document.get("operation") == "GOAL_SUBMIT":
        body = body.get("report") or {}
    page = _page(body)
    entry = document.get("operation") in {"RECORD_SHOW", "GOAL_SUBMIT", "GOAL_EXPORT"}
    dated = document.get("operation") == "EXPERIMENT_DELIVERY_EXPORT" and document.get(
        "update_publication_hash"
    )
    if not (dated or entry) or not isinstance(page, str):
        return {}
    if saved is None:
        day = (body.get("summary") or {}).get("entry_session") or "positions"
        name = f"report-{day}"
        if entry:
            from .record_report import short  # lazy: the page of an entry

            name = f"record-{short(str(body.get('id') or body['goal_id']))}"
        names = (f"{name}{f'-{n}' if n > 1 else ''}.html" for n in count(1))
        try:
            saved = next(
                path
                for path in (workspace / "output" / name for name in names)
                if _holds(path, page.encode("utf-8"))
            )
        except (LocalResearchClientError, OSError):
            return {}
    said = worded("record.report_page" if entry else "research_delivery.report_page")
    return {"report_page": {"file": str(saved.resolve()), "detail": said}}


_EXPORTS_A_PAGE: Final = frozenset(
    {
        "EVIDENCE_CRO_EXPORT",
        "EXPERIMENT_DELIVERY_EXPORT",
        "GOAL_EXPORT",
        "GOAL_SUBMIT",
        "RECORD_SHOW",
    }
)
"""The answers that hold a report's page, which a person opens and an agent never reads."""
PAGE_REFUSED: Final = "local_client.page_write_refused"


def pages_apart(
    workspace: Path, document: Mapping[str, Any], body: dict[str, Any], page: Mapping[str, Any]
) -> tuple[dict[str, Any], bool]:
    """An exported report's answer with the file of each page it holds where its text stood.

    Each `html` becomes `{"file": path}`: ``page``'s own file where the text is that page's
    (`report_page`), else one of the workspace's `output/pages` by its content, which the same page
    exported again finds there. A page that cannot be written is named by its refusal and never by
    its text; the answer's second part says that one was refused."""
    if document.get("operation") not in _EXPORTS_A_PAGE:
        return delivery_record(body), False
    first = (page.get("report_page") or {}).get("file")
    files = {Path(first).read_bytes().decode("utf-8"): first} if first else {}

    def named(text: str) -> object:
        if text not in files:
            digest = blake3_hex(blake3_digest(text.encode("utf-8")))
            path = (workspace / "output" / "pages" / f"{digest[:12]}.html").resolve()
            try:
                files[text] = str(path) if _holds(path, text.encode("utf-8")) else ""
            except (LocalResearchClientError, OSError):
                files[text] = ""
        return {"file": files[text]} if files[text] else {"failure_code": PAGE_REFUSED}

    def apart(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: named(part) if key == "html" and isinstance(part, str) else apart(part)
                for key, part in value.items()
            }
        return [apart(part) for part in value] if isinstance(value, list) else value

    record: dict[str, Any] = apart(delivery_record(body))
    return record, "" in files.values()


def _holds(path: Path, payload: bytes) -> bool:
    """Whether the file holds these bytes, written now where no file stands."""
    try:
        return bool(read_held(path) == payload)
    except FileNotFoundError:
        pass
    try:
        publish_whole(path, payload)
    except FileExistsError:
        return bool(read_held(path) == payload)
    return True


def _save_declaration(path: Path, body: dict[str, Any]) -> None:
    """The answer's editable declaration, for an author to edit: its ``yaml`` part, or
    its ``template`` in the declaration loader's dialect, as `feature controls` answers.
    When the answer carries the declaration's schema, its allowed values head the file as
    comments, which the loader ignores."""
    from alphalattice.protocols.research_authoring.selection import (  # lazy: write declarations
        allowed_value_notes,
        dump_declaration,
    )

    value = body.get("yaml")
    if not isinstance(value, str) and isinstance(body.get("template"), dict):
        value = dump_declaration(json.loads(json.dumps(body["template"], default=_json_value)))
    if not isinstance(value, str):
        raise LocalResearchClientError("local_client.declaration_unavailable")
    schema = (body.get("schemas") or {}).get("declaration")
    notes = allowed_value_notes(schema) if isinstance(schema, Mapping) else []
    if notes:
        value = "".join(f"# {note}\n" for note in ["Allowed values:", *notes]) + value
    _write_new(path, value.encode("utf-8"))


def publish_whole(
    path: Path,
    data: bytes,
    *,
    replace: bool = False,
    before_replace: Callable[[], None] | None = None,
) -> None:
    """Publish a complete sibling file. Without replacement, an occupied name is refused."""
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with staged.open("xb") as stream:
            stream.write(data)
        if replace:
            replace_with_retry(staged, path, before_replace=before_replace)
        else:
            publish_new(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def _write_new(path: Path, payload: bytes, *, replace: bool = False) -> None:
    """Write exclusively; an authorized replacement is put in place whole from a sibling file
    of its own writer, so of two at once the later stands and neither holds the other's bytes."""
    try:
        if replace:
            publish_whole(path, payload, replace=True)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(payload)
    except OSError as error:
        raise LocalResearchClientError("local_client.output_write_refused") from error


_SHOWN_REFERENCE = re.compile(r"(?<![/\\])" + WHOLE_REFERENCE.pattern + r"(?![/\\]|\.[A-Za-z])")
"""A whole hash or id outside a path: a path keeps its values whole, so it still opens."""
COMPACT_UUID_REFERENCE = r"[0-9a-f]{8}-[0-9a-f]{3}"
_SHORT_REFERENCE = re.compile(
    rf"{BLAKE3_TAG}[0-9a-f]{{12}}|(?<!{BLAKE3_TAG})[0-9a-f]{{12}}"
    rf"|{COMPACT_UUID_REFERENCE}"
)
"""The first twelve characters of a digest or UUID, with the BLAKE3 tag retained."""
_REFERENCE_KEYS = ("_id", "_hash", "_ids", "_hashes")
"""The fields that hold a typed reference, by their names' endings: a task, a plan, a hash."""
_SHOWN_SHORT_REFERENCE = re.compile(
    r"(?<![/\\0-9a-f-])(?:" + _SHORT_REFERENCE.pattern + r")(?![/\\0-9a-f-]|\.[A-Za-z])"
)


def reference_kind(name: str) -> str | None:
    """What a field's id names, by its name's end: `task_id` for `task_id`, `origin_task_id` and
    `task_ids` alike; None for a field that holds no reference."""
    if not name.endswith(_REFERENCE_KEYS):
        return None
    return "_".join(name.removesuffix("s").split("_")[-2:])


def reference_field(name: str | None) -> bool:
    """Whether a field names a subject a continuation carries from a saved answer.

    Schema-typed references and named locators, prefixed history entries and string ids, an
    authored selector such as a research input among them. Which of them the compact display
    shortens and the client reads back comes from the request contract.
    """
    return name is not None and (
        name.endswith(_REFERENCE_KEYS) or name in command_table()["references"]
    )


def _shortened(
    path: str, name: str | None, request: bool, fields: set[str], references: set[str]
) -> bool:
    """Shorten typed references and answer-only ids, keeping authored request values whole."""
    return path in references or (not request and path not in fields and reference_field(name))


def _reference_ledger(workspace: Path) -> str:
    try:
        return (workspace / "runtime" / REFERENCE_LEDGER_NAME).read_text(encoding="utf-8")
    except OSError:
        return ""


def _unique_prefixes(workspace: Path) -> Callable[[str, str], bool]:
    """Check the display against one snapshot of the ledger, only if it has references."""
    ledger: str | None = None

    def unique(full: str, prefix: str) -> bool:
        nonlocal ledger
        if ledger is None:
            ledger = "\n" + _reference_ledger(workspace)
        start = 0
        while (at := ledger.find("\n" + prefix, start)) >= 0:
            if not ledger.startswith(full, at + 1):
                return False
            start = at + len(full) + 1
        return True

    return unique


def short_references(
    value: Any,
    key: str | None = None,
    *,
    unique: Callable[[str, str], bool] | None = None,
) -> Any:
    """Keep the first twelve characters of a typed digest or UUID if its prefix is unique.
    BLAKE3 references keep their tag before those twelve characters.

    The client reads such a beginning back as the whole value (`whole_references`), so what is
    shown may be sent. Only a field that holds a reference is shortened, its list's items
    included: a path, a link, a command the Host wrote and every other text stay whole, since a
    directory named after a Task (`cro-<id>-r1`) must still open and its command still run.
    `--view full` and `--output` keep every value.

    Args:
        value: The display, or a part of it.
        key: The part's key, when it is a mapping's value or a list's under one.
        unique: A check against other values recorded for the served workspace.

    Returns:
        The display with the references' whole hashes and UUIDs shortened.
    """
    table = command_table()
    nested = set(table["request_paths"])
    request_roots = set(table["request_roots"])
    fields = nested | table["types"].keys()
    references = set(table["references"])

    def shorten(match: re.Match[str]) -> str:
        full = match.group(0)
        prefix = full[: 12 + (len(BLAKE3_TAG) if full.startswith(BLAKE3_TAG) else 0)]
        return prefix if unique is None or unique(full, prefix) else full

    def shown(part: Any, path: str, name: str | None, request: bool) -> Any:
        if isinstance(part, str):
            if _shortened(path, name, request, fields, references):
                return _SHOWN_REFERENCE.sub(shorten, part)
            return part
        if isinstance(part, dict):
            if name == "next_templates":
                return part  # a whole request template is accepted as printed
            operation = part.get("operation")
            if path in request_roots or (
                not request
                and isinstance(operation, str)
                and operation in table["fields"]
                and "schema_version" not in part
            ):
                path, request = "", True
            result = {}
            for key, item in part.items():
                child = f"{path}.{key}" if path else str(key)
                if not request and child not in nested:
                    child = str(key)
                result[key] = shown(item, child, str(key), request)
            return result
        if isinstance(part, list):
            return [
                shown(item, path if isinstance(item, str) else f"{path}[]", name, request)
                for item in part
            ]
        return part

    return shown(value, key or "", key, False)


def whole_references(document: dict[str, Any] | list[dict[str, Any]], workspace: Path) -> None:
    """Read each short reference in a request as its whole value, in place, before it is sent.

    A string of exactly the shape the compact display gives a hash or an id, standing in a
    field the request contract types as one (the table's `references`, at any depth, a list's
    items included), is read as the one value the Host has answered with that begins so: of
    several, the one it answered in a field of the same kind (`reference_kind`), since a Task and
    its try are made within one beginning.
    Such a field holds only issued values, so one that begins several values or none is refused.
    A field the contract does not type as a reference, an authored id among them, is sent byte
    for byte whatever the ledger holds, as is every other string, authored text included.

    Args:
        document: A request or a batch of independent requests, each read at its own root.
        workspace: The served workspace, whose runtime holds the Host's ledger.

    Raises:
        LocalResearchClientError: `local_client.short_reference_ambiguous` or
            `local_client.short_reference_unknown`.
    """
    ledger: list[str] = []  # read once, at the first short reference
    table = command_table()
    references = set(table["references"])
    request_roots = set(table["request_roots"])

    def wholes(short: str, path: str) -> list[str]:
        if not ledger:
            ledger.append(_reference_ledger(workspace))
        lines = re.findall(rf"^({short}[0-9a-f-]+)(?: (\w+))?$", ledger[0], flags=re.MULTILINE)
        kind = reference_kind(next(one for one in path.split(".")[::-1] if not one.isdigit()))
        own = {value for value, named in lines if named and named == kind}
        return sorted(own if len(own) == 1 else {value for value, _ in lines})

    def whole(value: Any, path: str, schema_path: str) -> Any:
        if isinstance(value, str):
            if schema_path not in references:
                return value

            def restore(match: re.Match[str]) -> str:
                short = match.group(0)
                candidates = wholes(short, path)
                if len(candidates) == 1:
                    return candidates[0]
                failure = LocalResearchClientError(
                    "local_client.short_reference_" + ("ambiguous" if candidates else "unknown")
                )
                failure.short_reference = {
                    "field": path,
                    "value": short,
                    "candidates": candidates[:5],
                }
                raise failure

            return _SHOWN_SHORT_REFERENCE.sub(restore, value)
        if isinstance(value, dict):
            if schema_path in request_roots:
                schema_path = ""
            return {
                name: whole(
                    item,
                    f"{path}.{name}" if path else str(name),
                    f"{schema_path}.{name}" if schema_path else str(name),
                )
                for name, item in value.items()
            }
        if isinstance(value, list):
            return [
                whole(
                    item,
                    f"{path}.{index}",
                    schema_path if isinstance(item, str) else f"{schema_path}[]",
                )
                for index, item in enumerate(value)
            ]
        return value

    for request in [document] if isinstance(document, dict) else document:
        request.update(whole(request, "", ""))


def _same(value: Any) -> Any:
    return value


def _context(
    workspace: Path,
    goal: str | None,
    body: dict[str, Any] | None = None,
    *,
    purpose: WorkspacePurpose | None = None,
) -> dict[str, Any]:
    """The context every answer names, as agent CLIs name their session: the workspace
    and how it was chosen (`WORKSPACE_FROM`), the goal the request counted toward and
    the agent session it came from."""
    headers = agent_provenance_headers(cli_invocation.environment())
    session = headers.get(AGENT_SESSION_HEADER)
    counted = (body or {}).get("attributed_goal_id")
    return {
        "workspace": str(workspace.resolve()),
        "workspace_from": WORKSPACE_FROM.get(),
        "purpose": purpose,
        "goal": counted if isinstance(counted, str) else goal,
        "agent_session": f"{headers[AGENT_VENDOR_HEADER]}:{session}" if session else None,
    }


COMPACT_ANSWER_BYTES = 32 * 1024
"""The stdout byte budget, shared by data, envelope metadata and whole offered requests."""
_DATA_FLOOR_BYTES = 1024
"""What a compact answer's data keeps at least: the names of the parts it leaves out."""
PRINTED_BYTES = 29_000
"""What one command prints in all, its progress lines and its answer: under the 30,000 characters
an agent host shows inline (Claude Code's Bash), past which the host saves the print to a file the
agent must then parse."""
_ANSWER_FLOOR_BYTES = 6 * 1024
"""The room a command's answer always keeps: its progress lines stop short of it."""
_WITHHELD = json.dumps(
    {
        "progress": "WITHHELD",
        "detail": "Later progress lines are left out so this command's answer prints whole.",
    }
)
_PROGRESS_ROOM = PRINTED_BYTES - _ANSWER_FLOOR_BYTES - len(_WITHHELD) - 1
BOUNDED_READ_BYTES = 12_000
"""What the compact and summary answers of `BOUNDED_READS` print at most: the parts their next
command reads, their offered commands and the --section path of each part left to the full
answer, which --view full and --output keep."""
BOUNDED_READS: Final = frozenset({("strategy-book", "controls")})
"""The reads, by noun and verb, whose whole answer runs past `BOUNDED_READ_BYTES` while their
next command reads a part of it."""
_HEAD_ROOM = 2_600
"""What an answer drawn as its head (`answer_heads`) keeps of its whole print: the person's words, a
next command from a release folder's long paths and the names of its parts."""
_HEAD_ROOM_ASKED = 2_400
"""The same once a line of the command has printed the person's words: the answer names them."""
_HEAD_LINES_ROOM = 400
"""What the step and stage lines before a head take of the rest, which a Task's receipt and an
opening's question may take whole: the answer's own parts hold every step."""


def answer_head(args: argparse.Namespace) -> answer_heads.Head | None:
    """The row of the command that was typed, whose summary and compact answers print as their
    head; none for `--view full`, a `--section`, a `--list-next` page or any other command."""
    asked = getattr(args, "section", None) or getattr(args, "list_next", False)
    if asked or getattr(args, "view", None) == "full":
        return None
    return answer_heads.HEADS.get(getattr(args, "command_words", None) or ("", ""))


def read_bound(args: argparse.Namespace) -> int:
    """What a command's answer prints at most, by the noun and verb it was typed with
    (`command_words`): a head's whole print, `BOUNDED_READ_BYTES` for a bounded read, else
    `PRINTED_BYTES`."""
    if answer_head(args) is not None:
        return answer_heads.PRINT_BYTES
    bounded = getattr(args, "command_words", None) in BOUNDED_READS
    return BOUNDED_READ_BYTES if bounded else PRINTED_BYTES


class _PrintAllowance:
    """One command's shared print allowance, including the timer's progress.

    A head's lines leave its answer `_HEAD_ROOM`; each that does not fit is counted by its kind.
    Any other command's stop at the first that does not fit.
    """

    def __init__(self, bound: int = PRINTED_BYTES, *, head: bool = False) -> None:
        self.bound, self.spent, self._withheld, self._lock = bound, 0, False, Lock()
        self.head = head
        self.whole = answer_heads.PRINT_BYTES if head else PRINTED_BYTES
        self.lines_spent = 0
        self.asked = False
        self.withheld: dict[str, int] = {}

    def holds(self, line: str, kind: str) -> bool:
        """Whether a head's line of this kind fits what its answer leaves."""
        asked = self.asked or kind == "prompt"
        room = self.whole - (_HEAD_ROOM_ASKED if asked else _HEAD_ROOM) - self.spent
        if kind not in {"prompt", "receipt"}:
            room = min(room, _HEAD_LINES_ROOM - self.lines_spent)
        return len(line.encode("utf-8")) + 1 <= room

    def emit(self, line: str, output: TextIO, *, kind: str) -> None:
        with self._lock:
            size = len(line.encode("utf-8")) + 1
            if self.head:
                if not self.holds(line, kind):
                    self.withheld[kind] = self.withheld.get(kind, 0) + 1
                    return
                self.asked = self.asked or kind == "prompt"
                self.lines_spent += 0 if kind in {"prompt", "receipt"} else size
            else:
                if self._withheld:
                    return
                if size > _PROGRESS_ROOM - self.spent:
                    self._withheld, line, size = True, _WITHHELD, len(_WITHHELD) + 1
            self.spent += size
            print(line, file=output, flush=True)

    def summary(self) -> str | None:
        """The exact count, on one existing progress line once the command stops."""
        with self._lock:
            return (
                json.dumps({"progress": "WITHHELD", "withheld": self.withheld})
                if self.withheld
                else None
            )


_PRINT: ContextVar[_PrintAllowance | None] = ContextVar("command_print", default=None)


@dataclass
class _SentWork:
    """A command's work sent through any of its client attachments."""

    latest: dict[str, str] | None = None


_SENT_WORK: ContextVar[_SentWork | None] = ContextVar("command_sent_work", default=None)
"""The running command's print allowance (`run`); none outside a command."""


def _host_may_hold_work(code: object, sent: _SentWork) -> bool:
    """Whether the Host may hold this command's work, so that its own line goes on with it: a
    request was cut on its way, or the Host was gone after an earlier one had been sent."""
    return code == DELIVERY_LOST or (
        code == "local_client.service_not_running" and sent.latest is not None
    )


_STILL_RUNNING: Final = {
    "status": "STILL_RUNNING",
    "next_action": "READ_ITS_STATUS_AND_WAIT_AGAIN",
    "detail": "shared.wait.timeout",
}
"""A wait's own step at its cap: its work goes on; read its status, then wait again."""


def _at_wait_cap(body: dict[str, Any]) -> bool:
    event = body.get("wait_event")
    return body.get("wait_status") == "MAX_WAIT_REACHED" or (
        isinstance(event, dict) and event.get("event") == "MAX_WAIT_REACHED"
    )


def _capped(body: dict[str, Any]) -> dict[str, Any]:
    """Fill the running answer's missing step while keeping the Host's own step."""
    if body.get("next_action") is not None or (
        body.get("status") != "STILL_RUNNING" and not _at_wait_cap(body)
    ):
        return body
    missing = {key: value for key, value in _STILL_RUNNING.items() if body.get(key) is None}
    return {**body, **missing}


def _print_room() -> int:
    """What the whole print leaves this command's answer after its progress lines, their closing
    count held back."""
    allowance = _PRINT.get()
    if allowance is None:
        return PRINTED_BYTES
    summary = allowance.summary()
    reserved = len(summary) + 1 if summary is not None else 0
    return allowance.whole - allowance.spent - reserved


def _laid_out(answer: dict[str, Any], bound: int | None) -> dict[str, Any]:
    """What this command prints, an answer that succeeded with what may follow by name and what
    each gives (`what_follows`), within ``bound``; any other as it stands."""
    if answer.get("outcome") not in {"OK", "PENDING"} or not any(map(answer.get, _NEXT_KEYS)):
        return answer
    from alphalattice.interface.local_application.what_follows import (  # lazy: an offer is made
        laid_out,
    )

    room = None if bound is None else bound - _size(answer)
    return laid_out(answer, room=room, measure=_size, language=ANSWER_LANGUAGE.get())


def _within_print(answer: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    """The answer with its next command only where the answer's own bound and the whole print
    hold it; `--view full` keeps it whole. A first use's own line too long for that is its
    template, the sentence left for the caller to put back; any other is left to `--section`, as
    every part that does not fit."""
    line, full = answer.get("next_command"), getattr(args, "view", None) == "full"
    over = _size(answer) + 1 - min(read_bound(args), _print_room())
    if full or not isinstance(line, str) or not 0 < over <= _size(line):
        return answer
    shown = {key: value for key, value in answer.items() if key != "next_command"}
    if args.command == "first-use" and (
        template := stand_in(line, str(args.objective), "sentence", shell())
    ):
        templates = {**(answer.get("next_templates") or {}), "first_use": template}
        return {**shown, "next_templates": templates}
    return {**shown, "omitted_sections": [*answer.get("omitted_sections", ()), "next_command"]}


def _to_judge(body: dict[str, Any]) -> dict[str, Any]:
    """The answer with the completion it offers left to a file: its judgments are the agent's to
    write, so its command never carries the submission it leaves open."""
    offers = body.get("next_requests") or {}
    complete = offers.get("complete")
    if not isinstance(complete, dict) or "goal_submission" not in complete:
        return body
    return {
        **body,
        "next_requests": {**offers, "complete": {**complete, "goal_submission": None}},
    }


def _headed(
    answer: dict[str, Any],
    head: answer_heads.Head,
    args: argparse.Namespace,
    messages: tuple[list[dict[str, Any]], list[str]] | None = None,
    sizes: Mapping[str, int] | None = None,
    *,
    short: Callable[[Any], Any] = short_references,
) -> dict[str, Any]:
    """The answer as its head (`answer_heads.draw`), within what the command's lines left of its
    print; its words for the person in the language of their own sentence, where it was given."""
    if isinstance(answer.get("error_info"), dict):
        most = min(ERROR_INFO_BYTES, answer_budget() // 4)
        answer = {**answer, "error_info": bounded_error_info(answer["error_info"], most)}
    said = getattr(args, "objective", None)
    way = {"summary_detail": worded("read.head")}  # how a part it names is read
    # A first use's long sentence may make its command too long for the print: its template instead.
    line = answer.get("next_command")
    template = stand_in(line, str(said), "sentence", shell()) if line and said else None
    language = language_of(str(said)) if said else ANSWER_LANGUAGE.get()
    shown = answer_heads.draw(
        answer,
        head,
        room=answer_budget() - _size(way) - 1,
        language=language,
        messages=messages,
        asked_already=(allowance := _PRINT.get()) is not None and allowance.asked,
        template={"first_use": template} if template else None,
        sizes=sizes,
        measure=_size,
    )
    if getattr(args, "view", None) != "summary":
        shown = short(shown)
    if cli_invocation.whole_answer() is not None and "ask_now" not in shown:
        # A call is given this answer alone: neither the line that asked nor the room it lacked
        # may cost it the question, whose replies it is offered.
        _path, words = answer_heads.asked(answer.get("data") or {}, language)
        shown |= {"ask_now": words} if words else {}
    return {**shown, **way} if shown["omitted_sections"] else shown


def answer_budget() -> int:
    """A compact or summary answer's bound, its envelope, offers and data together: what
    `PRINTED_BYTES` leaves after this command's progress lines (at least `_ANSWER_FLOOR_BYTES`,
    which they never spend), at most `COMPACT_ANSWER_BYTES` and the command's own bound."""
    allowance = _PRINT.get()
    bound = PRINTED_BYTES if allowance is None else allowance.bound
    return min(COMPACT_ANSWER_BYTES, bound, _print_room())


TABLE_BYTES: Final = 4_000
"""What a table's rows print within on a compact display, some 26 of the prices' ten columns:
the first rows with every column, and the rest a page. One row wider than this shows alone."""
_TEXT_SHOWN: Final = 900
"""How many characters a compact display shows of one text; a longer one is named by its size."""
_MARK_BYTES = 192
"""Reserved bytes for an omission and its path, so every waiting part fits."""
_REPRESENTATION = "COMPACT_DISPLAY_NOT_AN_AUTHORITY_DOCUMENT"
_FULL_RESPONSE = (
    "Each omitted part names a path to pass with --section when repeating a read. After a run, "
    "or submit, read its Task or its --output file. --view full prints all; --output saves the "
    "answer exactly, this envelope's `data` at the file's root (read `position` there, not "
    "`data.position`)."
)
"""A saved answer has the owner's data at its root, outside the envelope."""


def _size(value: Any) -> int:
    """The bytes the CLI prints for this value, before the line ending."""
    return printed_size(value, default=_json_value)


COMPACT_NEXT_BYTES = COMPACT_ANSWER_BYTES // 4


def next_share(budget: int) -> int:
    """What an answer bounded by ``budget`` gives its next requests: a quarter, at most
    `COMPACT_NEXT_BYTES`; `next_left` and --list-next read the rest."""
    return min(COMPACT_NEXT_BYTES, budget // 4)


"""What a compact answer's next requests print at most, their requests, commands and templates
together: the owner's first, in its order, while they fit; `next_left` counts the rest, which
`--list-next` lists a page at a time."""
_NEXT_KEYS = ("next_requests", "next_commands", "next_templates")


def _hold_next(answer: dict[str, Any], budget: int, *, strict: bool = False) -> None:
    """Keep request/command/template whole; strict budgets may omit an oversized first."""
    views = [value if isinstance(value, dict) else {} for value in map(answer.get, _NEXT_KEYS)]
    if _size(views) <= budget:
        return
    names = list(dict.fromkeys(name for view in views for name in view))
    kept: set[str] = set()
    size = 0
    for name in names:
        size += _size(name) + _size([view.get(name) for view in views])
        if size > budget and (kept or strict):
            break
        kept.add(name)
    for key, view in zip(_NEXT_KEYS, views, strict=True):
        if view:
            answer[key] = {name: value for name, value in view.items() if name in kept} or None
    answer["next_left"] = {"count": len(names) - len(kept), "list": "--list-next"}


ERROR_INFO_BYTES = COMPACT_ANSWER_BYTES // 4
"""What a bounded display's refusal metadata prints at most: its category, exact reason and
catalog words whole, then whole field violations in order while they fit."""


def bounded_error_info(info: dict[str, Any], budget: int = ERROR_INFO_BYTES) -> dict[str, Any]:
    """``info`` whole when it fits ``budget``; else whole leading field violations, with
    `field_violations_left` counting the rest and naming the --section page that reads them."""
    violations = info.get("field_violations")
    if _size(info) <= budget or not isinstance(violations, list):
        return info
    head = {**info, "field_violations": []}
    # The count and its page are held back at their longest so the violations shown stay whole.
    left = {"count": len(violations), "section": f"error_info.field_violations.{len(violations)}:"}
    size, kept = _size(head) + _size({"field_violations_left": left}), 0
    for item in violations:
        size += _size(item) + 2
        if size > budget:
            break
        kept += 1
    return {
        **head,
        "field_violations": violations[:kept],
        "field_violations_left": {
            "count": len(violations) - kept,
            "section": f"error_info.field_violations.{kept}:",
        },
    }


def _listing_page(
    listing: dict[str, Any], start: int, budget: int | None
) -> tuple[dict[str, Any], dict[str, Any] | None, list[str]]:
    """`--list-next`'s listing from its ``start``th entry, commands then templates.

    Within ``budget`` bytes, or whole when ``budget`` is None; beside it the count left and the
    option that lists them, when some are, and the name of each entry too long for any page,
    which the full answer holds whole.
    """
    entries = [
        (key, name, value)
        for key in ("next_commands", "next_templates")
        for name, value in (listing.get(key) or {}).items()
    ]
    page: dict[str, Any] = {"next_commands": None, "next_templates": None}
    # The count left and the option that lists them print beside the page, within the same
    # bytes: held back at their longest so commands remain whole.
    longest = {"count": len(entries), "list": f"--list-next --next-from {len(entries)}"}
    empty = size = _size(page) + _size(longest)
    passed, omitted = 0, list[str]()
    for key, name, value in entries[start:]:
        cost, whole = _size({name: value}), {name: value}
        if budget is not None and empty + cost > budget:  # no page holds it: named on this one
            cost, whole = _size(f"{key}.{name}") + (2 if omitted else len(_FULL_RESPONSE) + 64), {}
        if budget is not None and size + cost > budget and passed:
            break
        size += cost
        if whole:
            page[key] = {**(page[key] or {}), **whole}
        else:
            omitted.append(f"{key}.{name}")
        passed += 1
    left = max(0, len(entries) - start - passed)
    following = {"count": left, "list": f"--list-next --next-from {start + passed}"}
    return page, following if left else None, omitted


def _is_profile(body: Any) -> bool:
    return isinstance(body, dict) and body.get("status") == "GOAL_PROFILE"


def _profile_hint(answer: dict[str, Any], body: dict[str, Any]) -> None:
    if _is_profile(body):
        locale = {"zh": "zh-CN"}.get(ANSWER_LANGUAGE.get(), "en")
        answer["full_response"] = body["stdout_hint"][locale]


def _compact_frame(data: Any, omissions: list[str]) -> dict[str, Any]:
    return {
        "representation": _REPRESENTATION,
        "data": data,
        "omitted_sections": omissions,
        "full_response": _FULL_RESPONSE,
    }


def compact_display(
    body: Any,
    *,
    budget: int = COMPACT_ANSWER_BYTES,
    section: str = "",
    whole: bool = False,
) -> dict[str, Any]:
    """Project within budget without inventing values or changing the saved answer.

    Omissions name root --section paths, including list-tail pages (items.3:).
    Sections keep the requested part; refusals stay whole when they fit.
    Counts describe display size, never research coverage or an artifact identity.
    """
    trimmed: list[str] = []
    if isinstance(body, dict) and not section:
        raw = {"timing"}
        summary = body.get("summary")
        if isinstance(summary, dict) and "positions_count" in summary:
            raw |= {"publication", "history", "html", "listing_labels", "position_rows"}
        trimmed = [key for key in body if key in raw]
        body = {key: value for key, value in body.items() if key not in raw}
        if trimmed and len(raw) > 1:
            body["_omitted_keys"] = len(trimmed)
    if whole and _size(body) + _size(trimmed) + len(_FULL_RESPONSE) + 160 <= budget:
        return _compact_frame(body, trimmed)
    limit = budget
    for _ in range(4):
        shown = _compact(body, limit, section, list(trimmed))
        over = _size(shown) - budget
        if over <= 0:
            return shown
        # The tally is close, not exact (long keys, escapes): draw again with less.
        limit -= over + _MARK_BYTES
    return shown


_IMPORTANT: Final = frozenset(
    {
        "status",
        "session_binding",
        "native_observation",
        "wake_delivery",
        "person_review",
        "workbench",
        "answer_status",
        "task_lifecycle",
        "lifecycle",
        "disposition",
        "evidence_verification",
        "failure_code",
        "refused",
        "next_action",
        "ask_now",
        "person_questions",
        "next_requests",
        "plan_request",
        "submission_template",
        "limitations",
        "limits",
        "claim_limit",
        "checks",
        "deceives",
        "lacks",
        "looks",
        "warnings",
        "coverage",
        "required_actions",
        "missing",
        "review",
        "review_status",
        "remaining_bundles",
        "recommendation",
        "summary",
        "readout",
        "result",
        "position",
        "data_quality",
        "execution_preview",
        "progress",
        "stage_timing",
        "storage",
        "stage_updated_at",
        "activity_timing",
        "work_progress",
        "execution_intent",
        "execution_numerical_call_count",
        "declaration_changes",
        # What the next step reads from saved answers: a book's
        # activation, its dates, a curation's choices, an Evidence preview's sources and
        # scope. A strategy's dates keep one owner and are drawn with it.
        "activation",
        "choices",
        "source_inventory",
        "scope",
        # The step every printed answer leads with (STEP_FIELDS): a PM's key, whom a wait waits on.
        *STEP_FIELDS,
    }
)
"""The fields a compact view always keeps whole: an answer's state, its way on and its limits."""


STEP_PAYLOAD: Final = (
    "missing",
    "checkpoint",
    "pm_route",
    "summary",
    "messages",
    "facts",
    "points",
    "activation",
    "schedule",
    "review_selector",
    "report",
)
"""What an answer's next move reads (`step_payload`): items a Goal submission lacks, a road's
checkpoint (its next action, each Analyst bundle and its route), the PM's route, the owner's own
digest (a report's positions and the committee's verdict), the floor messages addressed to the
reader, the floor's citable facts and its points, each with the holdings it targets, a book's
activation (its request and standing), an update's schedule (its formation close and entry open)
and its positions' basis (`review_selector`) and a completed Goal's report (its proof)."""


def step_payload(body: Mapping[str, Any], budget: int) -> tuple[dict[str, Any], list[str]]:
    """The parts of ``body`` its next move reads, each whole while together, with the section
    paths of what they leave out, they fit three quarters of ``budget``, the bytes the drawing
    still has; a part past it draws as any other.

    The floor's messages claim their room in their leanest drawing first, the texts `for_you`
    names whole but one past half that room, which is left out by its read, so the parts after
    them keep theirs; the room left then gives them back their
    other fields, every field where the originals fit (`_addressed`). A keyed member's wait
    reads exactly the messages shown whole as delivered (`_delivered`).

    A part too large whole draws its members (`_members`), so its next request and proof read
    beside the step and its evidence stays at its full answer."""
    drawn: dict[str, list[tuple[Any, list[str], int]]] = {}
    room = budget * 3 // 4
    for key in STEP_PAYLOAD:
        if key not in body:
            continue
        part = body[key]
        sized: list[tuple[Any, list[str], int]]
        if key == "messages":
            addressed = set(body.get("for_you") or ())
            if not addressed and body.get("settled") is True and isinstance(part, list):
                # A settled floor's verdict reads the whole debate, each message addressed.
                addressed = {m.get("id") for m in part if isinstance(m, dict)}
            if not addressed or not isinstance(part, list):
                continue
            drawings = [_addressed(part, addressed, cut, over=room // 2) for cut in (4, 3, 2, 1, 0)]
            sized = [(value, marks, _size(value) + _size(marks)) for value, marks in drawings]
        elif isinstance(part, Mapping):
            # Each member measured once; a part past its room draws its members from those counts.
            whole, members = _measured(part, 2)
            if whole <= room:
                sized = [(part, [], whole)]
            else:
                shown, marks, spent = _members(part, key, room, members or {})
                sized = [(shown, marks, spent + _size(marks))]
        else:
            sized = [(part, [], _size(part))]
        if sized[0][2] <= room:
            drawn[key], room = sized, room - sized[0][2]
    if len(messages := drawn.get("messages", [])) > 1:
        room += messages[0][2]
        fits = [drawing for drawing in messages if drawing[2] <= room]
        drawn["messages"] = [fits[-1]]
    kept = {key: drawings[0][0] for key, drawings in drawn.items()}
    return kept, [mark for drawings in drawn.values() for mark in drawings[0][1]]


def _measured(value: Any, depth: int) -> tuple[int, dict[str, Any] | None]:
    """``value``'s printed bytes (`_size`) and, for a mapping ``depth`` levels down, each member's
    own: every leaf serialized once, the mapping's bytes summed from its members'."""
    if depth > 0 and isinstance(value, Mapping) and value:
        members = {key: _measured(item, depth - 1) for key, item in value.items()}
        entries = sum(_size(key) + 2 + size for key, (size, _inner) in members.items())
        return 2 + entries + 2 * (len(members) - 1), members
    return _size(value), None


def _members(
    part: Mapping[str, Any],
    path: str,
    room: int,
    members: dict[str, Any],
) -> tuple[dict[str, Any], list[str], int]:
    """A part too large whole, within ``room`` bytes, from its members' counts (`_measured`):
    what a compact view always keeps whole first (its status, next requests and proof), then its
    other members smallest first, each whole while it fits; a mapping member too large whole drawn
    the same way; the section paths of the members left out, which its full answer holds; and the
    bytes the drawing prints."""
    order = sorted(part, key=lambda key: (key not in _IMPORTANT, members[key][0]))
    shown: dict[str, Any] = {}
    marks: list[str] = []
    spent = marked = 2  # each one's brackets
    for key in order:
        (size, inner), at = members[key], f"{path}.{key}"
        head = _size(key) + 2 + (2 if shown else 0)
        mark = _size(at) + 2
        if spent + head + size + marked + mark <= room:
            shown[key], spent = part[key], spent + head + size
            continue
        if inner is not None:
            drawn, more, used = _members(part[key], at, room - spent - head - marked, inner)
            if drawn:
                shown[key], spent = drawn, spent + head + used
                marks.extend(more)
                marked += sum(_size(m) + 2 for m in more)
                continue
        marks.append(at)
        marked += mark
    return shown, marks, spent


def _addressed(
    messages: list[Any], addressed: set[str], cut: int, *, over: int
) -> tuple[list[Any], list[str]]:
    """The floor's messages with ``cut`` of their parts left out, in the order the addressed
    keep theirs longest: none, the others' rows, also their texts, also the addressed rows, also
    an addressed text longer than ``over`` bytes, which no drawing holds whole beside the rest;
    and the section paths of what is left out."""
    shown: list[Any] = []
    marks: list[str] = []
    for index, message in enumerate(messages):
        if not isinstance(message, dict):
            shown.append(message)
            continue
        message, other = dict(message), message.get("id") not in addressed
        row, text = message.get("row"), message.get("text")
        if isinstance(row, dict) and (cut >= 3 or (other and cut >= 1)):
            message["row"] = {"_omitted": "collection", "item_count": len(row)}
            marks.append(f"messages.{index}.row")
        if isinstance(text, str) and (
            (other and cut >= 2) or (cut >= 4 and len(text.encode("utf-8")) > over)
        ):
            message["text"] = {"_omitted": "text", "utf8_bytes": len(text.encode("utf-8"))}
            marks.append(f"messages.{index}.text")
        shown.append(message)
    return shown, marks


def _table(body: Mapping[str, Any], room: int) -> tuple[dict[str, Any], list[str]]:
    """A SELECT's answer as a table: its column names once and its first rows, each with every
    column; and the section paths of the rows, and of the long texts, left out. Nothing where
    ``body`` holds no table, or not one row of it fits ``room``."""
    columns, rows = body.get("columns"), body.get("rows")
    if not (
        isinstance(columns, list)
        and isinstance(rows, list)
        and all(isinstance(row, list) and len(row) == len(columns) for row in rows)
    ):
        return {}, []
    shown: list[list[Any]] = []
    marks: list[str] = []
    spent = 0
    for at, row in enumerate(rows):
        long = [n for n, cell in enumerate(row) if _size(cell) > _TEXT_SHOWN]
        drawn = [
            {"_omitted": "text", "utf8_bytes": len(str(cell).encode("utf-8"))}
            if n in long
            else cell
            for n, cell in enumerate(row)
        ]
        spent += _size(drawn) + 2
        if shown and spent > TABLE_BYTES:
            break
        shown.append(drawn)
        marks += [f"rows.{at}.{n}" for n in long]
    if len(shown) == len(rows):
        table: dict[str, Any] = {"columns": columns, "rows": shown}
    else:
        marks.append(f"rows.{len(shown)}:")
        tail = {"_omitted": "list_tail", "item_count": len(rows), "preview": shown}
        table = {"columns": columns, "rows": tail}
    return (table, marks) if _size(table) + _size(marks) <= room else ({}, [])


def _is_step(value: dict[str, Any], path: str) -> bool:
    """Whether a part is one next step, which is taken as it stands: a view shows it whole or
    names it, never without its tool's name or one of its fields."""
    return "mcp_tool" in value or path.rpartition(".")[0].endswith("next_requests")


def _compact(body: Any, budget: int, section: str, omissions: list[str]) -> dict[str, Any]:
    """One drawing of ``compact_display`` within ``budget`` bytes by its own tally."""
    remaining = 300
    spent = len(_REPRESENTATION) + len(_FULL_RESPONSE) + 120 + _size(omissions)
    pending: deque[tuple[Any, str, int, Any, str | int]] = deque()
    important = _IMPORTANT - {"coverage"} if _is_profile(body) else _IMPORTANT

    def room() -> int:
        return budget - spent - len(pending) * _MARK_BYTES

    def part(path: str, key: str | int) -> str:
        return f"{path}.{key}" if path else str(key)

    def mark(path: str, omitted: dict[str, Any]) -> dict[str, Any]:
        nonlocal spent
        # A part of a text's JSON preview is read as the text it came from; the part this
        # display shows is never its own continuation (--output keeps it whole).
        name = path.split(".preview", 1)[0]
        if name and name != section and name not in omissions:
            omissions.append(name)
            spent += _size(name) + 2
        spent += _size(omitted)
        return omitted

    def render(value: Any, path: str, depth: int) -> Any:
        nonlocal remaining, spent
        remaining -= 1
        # Reserve queued siblings before expanding a deeper receipt. A left
        # comparison must not consume the right subject's display budget.
        available = max(0, remaining - len(pending))
        if isinstance(value, str) and (len(value) > _TEXT_SHOWN or _size(value) > room()):
            encoded = value.encode("utf-8")
            omitted = {
                "_omitted": "text",
                "utf8_bytes": len(encoded),
            }
            if (path == "json" or path.endswith(".json")) and depth < 5 and available:
                with suppress(ValueError):
                    pending.append(
                        (json.loads(value), path + ".preview", depth + 1, omitted, "preview")
                    )
            return mark(path, omitted)
        if not isinstance(value, dict | list):
            spent += _size(value)
            return value
        if isinstance(value, list) and depth == 0 and section:
            # A section's list: its leading items whole, as many as fit, the rest a page.
            leading: list[Any] = []
            size = 2
            for item in value:
                if spent + size + _size(item) + 2 + _MARK_BYTES > budget:
                    break
                leading.append(item)
                size += _size(item) + 2
            if leading:
                spent += size
                if len(leading) == len(value):
                    return leading
                # A page of a page is named from the list it pages: `items.122:`.
                stem, _dot, last = path.rpartition(".")
                paged = _PAGE.fullmatch(last)
                rest = (
                    f"{stem}.{int(paged.group(1) or 0) + len(leading)}:{paged.group(2)}"
                    if paged and stem
                    else part(path, f"{len(leading)}:")
                )
                tail = mark(rest, {"_omitted": "list_tail"})
                return {**tail, "item_count": len(value), "preview": leading}
        if depth and isinstance(value, dict) and _is_step(value, path):
            if (size := _size(value)) > room():
                return mark(path, {"_omitted": "collection", "item_count": len(value)})
            spent += size
            return value
        # Each part shown keeps a mark's room until it is drawn; one more for this one's own.
        fits = max(0, room() // _MARK_BYTES - 1)
        if (not (available and fits) and value) or depth > 6:
            return mark(path, {"_omitted": "collection", "item_count": len(value)})
        if isinstance(value, list):
            count = min(3 if len(value) > 8 else len(value), available, fits)
            items: list[Any] = [None] * count
            spent += 2 + 2 * count
            pending.extend(
                (v, part(path, i), depth + 1, items, i) for i, v in enumerate(value[:count])
            )
            if count < len(value):
                tail = mark(part(path, f"{count}:"), {"_omitted": "list_tail"})
                return {**tail, "item_count": len(value), "preview": items}
            return items
        keys = sorted(
            value,
            key=lambda key: (
                key not in important and not key.endswith(("_hash", "_id", "_at", "_through")),
                key,
            ),
        )
        count = min(40, available, len(keys), fits)
        shown: dict[str, Any] = {}
        spent += 2 + sum(_size(str(key)) + 4 for key in keys[:count])
        pending.extend((value[key], part(path, key), depth + 1, shown, key) for key in keys[:count])
        if len(keys) > count:
            if path == section:
                # The display's top: a key left out is a `--section` part; a deeper one reads whole.
                for key in keys[count:]:
                    if room() < _MARK_BYTES:
                        break
                    mark(part(path, key), {})
            else:
                mark(path, {})
            shown["_omitted_keys"] = len(keys) - count
        return shown

    # What a result can claim and what its flow needs next, which an agent reads first, are
    # bounded by their owners (five studies of each result at most), so they show whole and
    # spend only their own size. So do the page links an agent gives the person,
    # which callers read back from saved answers, and the fixed words on how a first use's
    # next command runs and waits.
    kept = (
        {
            key: body[key]
            for key in (
                "standing",
                "review_standing",
                "prerequisites",
                "local_web_url",
                "navigation",
                "next_command_launch",
            )
            if key in body
        }
        if isinstance(body, dict) and not section
        else {}
    )
    if isinstance(body, dict) and not section:
        # Preserve the tool owner's compact signals before drawing its larger evidence.
        signals = {key: body[key] for key in ("warnings", "checks") if key in body}
        available = budget - spent
        if signals and (size := _size(signals)) <= budget // 4:
            kept.update(signals)
            available -= size
        payload, marks = step_payload(body, available)
        table, left = _table(body, available - _size(payload) - _size(marks))
        kept.update(payload | table)
        omissions.extend(mark for mark in (*marks, *left) if mark not in omissions)
        spent += _size(marks) + _size(left)
    if isinstance(body, dict) and not section and isinstance(body.get("error_info"), dict):
        # A refusal's category, reason and whole field paths read first, within their own share.
        kept["error_info"] = bounded_error_info(
            body["error_info"], min(ERROR_INFO_BYTES, budget // 4)
        )
        if left := kept["error_info"].get("field_violations_left"):
            omissions.append(left["section"])
    spent += _size(kept)
    rest = {k: v for k, v in body.items() if k not in kept} if kept else body
    displayed = render(rest, section, 0)
    while pending:
        value, path, depth, parent, key = pending.popleft()
        parent[key] = render(value, path, depth)
    return _compact_frame({**kept, **displayed} if kept else displayed, omissions)


_PAGE = re.compile(r"(\d*):(\d*)")


def _step(value: Any, parts: list[str], at: int) -> tuple[Any, int] | None:
    """What part ``at`` of a section path names in ``value``, and how many parts it took: a
    mapping's key (one holding dots, `manifest.json`, takes several), a list's index, or a page
    of a list (`3:`, `3:40`); None where ``value`` holds no such part."""
    name = parts[at]
    if isinstance(value, dict):
        for end in range(at + 1, len(parts) + 1):
            if (key := ".".join(parts[at:end])) in value:
                return value[key], end - at
        return None
    if isinstance(value, list) and (page := _PAGE.fullmatch(name)):
        try:
            start, stop = (int(bound) if bound else None for bound in page.groups())
        except ValueError:
            return None
        return value[start:stop], 1
    if isinstance(value, list) and name.isdigit():
        try:
            index = int(name)
        except ValueError:
            return None
        if index < len(value):
            return value[index], 1
    return None


def answer_part(body: dict[str, Any], path: str) -> dict[str, Any]:
    """One part of an answer by its dotted path, a list's item by its index.

    ``result.evidence_report.items.0`` is the first Factor's evidence and ``items.3:`` its
    items from the fourth on, a page the compact view names; `schema show` outlines a
    readback's parts (``schema show``'s `answer_parts`). A part whose unit the answer names in its
    ``metric_units`` carries it. `data`, where the answer has no part so named, is all of it.
    """
    if path == answer_heads.WHOLE not in body:
        return {"section": path, "value": body}
    value: Any = body
    parts, at = path.split("."), 0
    while at < len(parts):
        step = _step(value, parts, at)
        if step is None:
            reached = ".".join(parts[: at + 1])
            raise LocalResearchClientError("local_client.section_unknown:" + reached)
        value, taken = step
        at += taken
    units = body.get("metric_units")
    unit = units.get(path) if isinstance(units, dict) else None
    return {"section": path, "value": value, **({"unit": unit} if unit else {})}


SAVED_ANSWER_BYTES = 4 * 1024 * 1024
"""The CLI saved-answer reader's input size limit."""


def _read_saved_snapshot(
    path: Path, limit: int, *, expected_digest: str | None = None
) -> tuple[bytes, dict[str, Any]]:
    """Validate one full saved owner snapshot and retain the original bytes."""
    from alphalattice.protocols.research_authoring.selection import (  # lazy: read YAML answers
        load_safe_yaml_document,
        yaml,
    )

    raw, text = _document_read(path, limit, expected_digest=expected_digest)
    if text.lstrip().startswith("<"):
        raise LocalResearchClientError("local_client.saved_answer_format_unavailable:html")
    try:
        try:
            body = json.loads(text)
        except ValueError:
            # Full exported answers are trees. Refuse scalar aliases too, before
            # a short YAML file can expand them repeatedly during JSON serialization.
            if any(isinstance(token, yaml.tokens.AliasToken) for token in yaml.scan(text)):
                raise ValueError("not a JSON tree") from None
            body = load_safe_yaml_document(text)
        if not isinstance(body, dict):
            raise ValueError("not an owner answer")
        # Reject YAML aliases before the JSON export: a small file cannot amplify its containers.
        stack: list[Any] = [body]
        seen: set[int] = set()
        while stack:
            value = stack.pop()
            if isinstance(value, (dict, list)):
                if id(value) in seen:
                    raise ValueError("not a JSON tree")
                seen.add(id(value))
            if isinstance(value, dict):
                if any(not isinstance(key, str) for key in value):
                    raise ValueError("not JSON-compatible keys")
                stack.extend(value.values())
            elif isinstance(value, list):
                stack.extend(value)
        json.dumps(body, allow_nan=False)
    except (ValueError, TypeError, RecursionError, yaml.YAMLError) as error:
        failure = LocalResearchClientError("local_client.saved_answer_invalid")
        failure.document_location = {
            "file": str(path),
            "expected": "a full saved owner answer as a JSON-compatible mapping",
        }
        mark = getattr(error, "problem_mark", None)
        if mark is not None:
            failure.document_location.update({"line": mark.line + 1, "column": mark.column + 1})
        raise failure from error
    if (
        _cut(body)
        or body.get("representation") in (_REPRESENTATION, "alphalattice.read-summary.v1")
        or "omitted_sections" in body
    ):
        raise LocalResearchClientError("local_client.saved_answer_incomplete")
    if {"schema_version", "operation", "outcome", "data", "timing"} <= body.keys():
        raise LocalResearchClientError("local_client.saved_answer_invalid")
    return raw, body


def saved_answer_bytes(path: Path, *, size: int, digest: str) -> bytes:
    """Read the exact sealed bytes of a full saved owner snapshot."""
    return _read_saved_snapshot(path, size, expected_digest=digest)[0]


def saved_answer(
    path: Path, *, section: str | None = None, list_sections: bool = False
) -> dict[str, Any]:
    """Read a full owner snapshot without a Host or reverification.

    Selections retain the full owner answer. Requests stay data; references stay whole.

    Args:
        path: Full JSON/YAML, or ``-`` for stdin.
        section: Owner path, index or slice.
        list_sections: Select root paths.

    Returns:
        Snapshot, full answer and selected part or paths.

    Raises:
        LocalResearchClientError: Invalid file, representation or path.
    """
    _, body = _read_saved_snapshot(path, SAVED_ANSWER_BYTES)
    if section is not None and list_sections:
        raise LocalResearchClientError("local_client.saved_answer_invalid")
    reading: dict[str, Any] = {
        "snapshot": {
            "file": "-" if path == Path("-") else str(path.resolve()),
            "claim": "HISTORICAL_SAVED_ANSWER_NOT_REVERIFIED",
        },
        "answer": body,
    }
    if section is not None:
        try:
            reading.update(answer_part(body, section))
        except LocalResearchClientError as error:
            reached = str(error).partition(":")[2]
            failure = LocalResearchClientError(
                "local_client.saved_answer_section_unknown:" + reached
            )
            failure.sections = _section_parts(body, section)
            raise failure from error
    elif list_sections:
        reading["sections"] = list(body)
    return reading


def _section_parts(body: dict[str, Any], path: str) -> list[str]:
    """The parts an answer holds where a ``--section`` path stopped, each a path the next call
    can ask for: the owner's outcome stands beside them."""
    value: Any = body
    parts, at = path.split("."), 0
    while at < len(parts):
        step = _step(value, parts, at)
        if step is None:
            stem = ".".join(parts[:at])
            names = (
                [str(name) for name in value]
                if isinstance(value, dict)
                else [str(index) for index in range(len(value))]
                if isinstance(value, list)
                else []
            )
            return [f"{stem}.{name}" if stem else name for name in names]
        value, taken = step
        at += taken
    return []


def _next_commands(
    body: dict[str, Any],
    workspace: Path,
    *,
    listed: bool = False,
    left: bool = False,
    options: tuple[str, ...] = (),
) -> dict[str, Any] | None:
    """Each next request the owner offers, as the checkout's command that sends it.

    Every answer carries its top level's; ``--list-next`` (``listed``) lists the listed items'
    as well, where a pending decision carries its own, so the answer stays its size.
    A request that leaves a choice is never a runnable command: ``left`` gives those instead,
    each a template with the fields to choose or the condition to wait for.
    """
    offered = offered_requests(body) if listed else body.get("next_requests")
    waiting = body.get("next_templates") if left else None
    if not offered and not waiting:
        return None
    if not listed and isinstance(waiting, dict):
        offered = {
            **(offered if isinstance(offered, dict) else {}),
            **{
                name: template
                for name, template in waiting.items()
                if isinstance(template, dict) and template.get("operation")
            },
        }
    prefix = entry(workspace, options)
    found: dict[str, Any] = {}
    for name, request in offered.items() if isinstance(offered, dict) else ():
        if not isinstance(request, dict):
            continue
        fields = _cli_choices(request)
        if bool(fields) != left:
            continue
        line = command(request, prefix=prefix)
        if line is not None:
            if (
                name == "wait"
                and body.get("failure_code") == "local_client.request_invalid"
                and request.get("operation") == "STATUS"
            ):
                line += " --wait"
            found[name] = {"command": line, "choose": fields} if left else line
    if isinstance(waiting, dict):
        for name, template in waiting.items():
            if (
                isinstance(template, dict)
                and isinstance(request := template.get("request"), dict)
                and isinstance(condition := template.get("condition"), str)
                and (line := command(request, prefix=prefix))
            ):
                found[name] = {"command": line, "condition": condition}
    return found or None


RECONNECT: frozenset[str] = frozenset(
    {
        "local_client.service_not_running",
        "local_client.connection_lost_task_may_still_run",
        "local_client.connection_unreadable",
        "local_web.external_workspace_or_instance_mismatch",
        "local_web.external_token_invalid",
    }
)
"""What a Host that stopped or restarted answers: the waiter re-reads the connection file and
waits on, since the Task it waits for runs on under Task Control (WK)."""


def _deadline(max_wait: float | None) -> float:
    """A waiter's deadline; one that is reached ends MAX_WAIT_REACHED, its work continuing."""
    return time.monotonic() + cli_invocation.time_left(_max_wait(max_wait), waiting=True)


def _max_wait(given: float | None) -> float:
    """--max-wait, above 0 and at most the hour every wait has, or that hour when omitted."""
    if given is not None and not (math.isfinite(given) and 0 < given <= WAIT_CEILING):
        raise LocalResearchClientError("local_client.max_wait_invalid")
    return WAIT_CEILING if given is None else given


class _WorkWait(TypedDict, total=False):
    """What `exchange` is given beside a request that has a wait of its own."""

    timeout: float


def _work_wait(document: dict[str, Any], max_wait: float | None = None) -> _WorkWait:
    """The `timeout` of a request that does a whole store's work (`STORE_WORK`): the wait every
    followed command has. Any other request keeps its client's own."""
    if document.get("operation") not in STORE_WORK:
        return {}
    return {"timeout": _deadline(max_wait) - time.monotonic()}


def _sleep_before_read(delay: float, deadline: float) -> bool:
    """Sleep only to the cap; a completed sleep always has a read after it."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return False
    pause(min(delay, remaining))
    return True


def _read_through_restarts(
    client: LocalResearchClient,
    document: dict[str, Any],
    deadline: float,
    *,
    margin: float | None = None,
) -> tuple[LocalResearchClient, dict[str, Any] | None]:
    """Read through a slow reply or a restart within the caller's wait budget; a long poll's
    answer has `margin` seconds past the Host's wait to arrive (`_POLL_MARGIN` unless named)."""
    margin = _POLL_MARGIN if margin is None else margin

    def read(read_by: float, *, reply_pending: bool) -> tuple[dict[str, Any] | None, bool]:
        remaining = max(0.0, read_by - time.monotonic())
        request = {k: v for k, v in document.items() if k != "wait_seconds"}
        socket_budget = getattr(client, "timeout", None) or DEFAULT_HTTP_WAIT_SECONDS
        timeout = remaining if reply_pending else remaining + margin
        # Leave reply time inside the socket budget, even with a short --request-timeout.
        wait_seconds = min(document.get("wait_seconds", 0.0), min(socket_budget, timeout) - margin)
        if wait_seconds > 0:
            request["wait_seconds"] = wait_seconds
            timeout = wait_seconds + margin
        try:
            body = client.request(request, timeout=timeout)
        except LocalResearchClientError as error:
            if str(error) not in RECONNECT:
                raise
            return None, isinstance(error.__cause__, TimeoutError)
        if str(body.get("refused") or body.get("failure_code") or "") in RECONNECT:
            return None, False
        return body, False

    body, reply_pending = read(deadline, reply_pending=False)
    delay, first_loss = 1.0, None
    while body is None:
        if first_loss is None and not reply_pending:
            if getattr(getattr(client, "connection", None), "launch", None) == "foreground":
                return client, _follow_lost(document)
            first_loss = time.monotonic()
        # Only an answer ends the reconnect window once the first loss is confirmed.
        ready_by = None if first_loss is None else first_loss + HOST_READY_SECONDS
        read_by = deadline if ready_by is None else min(deadline, ready_by)
        if not _sleep_before_read(delay, read_by) or (
            reply_pending and time.monotonic() >= read_by
        ):
            return client, _follow_lost(document) if ready_by == read_by else None
        delay = min(delay * 2, 30.0)
        if not reply_pending:
            with suppress(LocalResearchClientError):
                client = LocalResearchClient(
                    client.workspace,
                    timeout=getattr(client, "timeout", DEFAULT_HTTP_WAIT_SECONDS),
                    goal=getattr(client, "goal", None),
                    require_current_build=True,
                )
        body, reply_pending = read(read_by, reply_pending=reply_pending)
    return client, body


def _follow_lost(document: dict[str, Any]) -> dict[str, Any]:
    """End a disconnected follow and offer the read of its original subject."""
    code = "local_client.connection_lost_task_may_still_run"
    refusal = client_refusal(code)
    read = {k: v for k, v in document.items() if k not in {"wait_seconds", "goal_seen"}}
    if read["operation"] == "GOAL_NARRATIVE":
        read["operation"] = "GOAL_SHOW"
    return {
        "status": "REFUSED",
        "failure_code": code,
        "detail": refusal.detail,
        "next_action": refusal.next_action,
        **({"task_id": document["task_id"]} if "task_id" in document else {}),
        **({"next_requests": {"read": read}} if document.get("committee_key") is None else {}),
    }


_POLL_MARGIN = 5.0
HOST_WAIT = 20.0
"""Seconds a goal's or a floor's read may wait at the Host for its news: the long poll's most."""
"""Seconds a request may run past a waiter's deadline: a long poll asks the Host for no more
than the time left, and its answer needs a moment to arrive."""


def _kept_options(
    client: LocalResearchClient, view: str = "compact", *, keep_goal: bool = True
) -> tuple[str, ...]:
    """Keep the view, language and, unless closed, the named goal in the next command."""
    language = ANSWER_LANGUAGE.get()
    goal = getattr(client, "goal", None) if keep_goal else None
    return (
        *(("--view", view) if view != "compact" else ()),
        *(("--lang", language) if language != "en" else ()),
        *(("--goal", goal) if goal else ()),
    )


def _entry_of(client: LocalResearchClient) -> tuple[str, ...]:
    """A printed command's entry: the checkout's own, its workspace and this call's kept
    context (`_kept_options`)."""
    return entry(client.workspace, _kept_options(client))


_FollowReceipt = Callable[[LocalResearchClient, dict[str, Any] | None, dict[str, Any]], None]


def _write_progress(body: dict[str, Any], allowance: _PrintAllowance | None = None) -> None:
    """One progress line on the command's stderr, within its print allowance (`_PRINT`, or
    ``allowance``, the one a timer's thread carries)."""
    if "ask_now" in body:
        kind = "prompt"
    elif "preview" in body:
        kind = "preview"
    elif "read" in body:
        kind = "receipt"
    elif body.get("flow") == "first_use" and "step" in body:
        kind = "step"
    else:
        kind = "task"
    _progress_line(json.dumps(body), allowance=allowance or _PRINT.get(), kind=kind)


def _progress_line(
    line: str, *, allowance: _PrintAllowance | None = None, kind: str = "task"
) -> None:
    """Flush a progress line, spending from its allowance when present."""
    output = cli_invocation.stream(error=True)
    try:
        if allowance is None:
            print(line, file=output, flush=True)
        else:
            allowance.emit(line, output, kind=kind)
    except OSError as error:
        if not cli_invocation.closed_output_pipe(error, output):
            raise


def _follow_receipt(
    client: LocalResearchClient,
    body: dict[str, Any] | None,
    read: dict[str, Any],
    *,
    output: Path | None = None,
    format: str = "json",
    saved: list[Path | None] | None = None,
    replace: bool = False,
) -> None:
    """Flush the Task receipt before blocking or progress."""
    recovery, written = read, None
    try:
        if output is not None and format in {"json", "yaml"}:
            if body is not None:
                _save_output(
                    output,
                    body,
                    format,
                    replace=replace or bool(saved and saved[0]),
                )
                written = output
                if saved is not None:
                    saved[:] = [output]
            recovery = {**read, "format": format, "output": str(_next_output(output))}
    finally:
        allowance = _PRINT.get()
        way_on = {"follow": read, "returns": _follow_returns()}
        _write_progress(
            {
                "task_id": read.get("task_id"),
                "read": f"{command(recovery, prefix=_entry_of(client))} --wait",
                **output_fields(written, replaced=replace),
                **({} if allowance is not None and allowance.head else way_on),
            }
        )


def _attempt_began(body: dict[str, Any], sent_at: datetime | None) -> datetime | None:
    """When the RUN sent then began the attempt it follows; None for a Task joined in flight,
    which keeps the incidents of the attempt that runs."""
    return None if body.get("status") == "REUSED_IN_FLIGHT" else sent_at


def _incident_before_run(incident: dict[str, Any], sent_at: datetime | None) -> bool:
    """An incident of an earlier attempt: one dated before the RUN that started or resumed this
    Task (`sent_at`), or one that asks to recover a Task that has not stopped, so runs again."""
    if incident.get("code") == "task_runtime.recovery_required":
        return True
    at = incident.get("detected_at")
    if sent_at is None or not isinstance(at, str):
        return False
    try:
        return datetime.fromisoformat(at) < sent_at
    except (ValueError, TypeError):
        return False


def _follow(
    client: LocalResearchClient,
    body: dict[str, Any],
    max_wait: float | None,
    *,
    each_stage: bool = False,
    deadline: float | None = None,
    receipt: _FollowReceipt = _follow_receipt,
    rebind: Callable[[LocalResearchClient], None] | None = None,
    until_offer: str | None = None,
    run_sent_at: datetime | None = None,
) -> dict[str, Any]:
    """Follow work across Host restarts, ending at an action, stage boundary or deadline.

    A chain rebinds its next request to a replacement Host after a successful status read.
    """
    _max_wait(max_wait)
    trial = body.get("feature_trial_id") if body.get("status") == "FEATURE_TRIAL" else None
    # A promotion follows its new Alpha Task, not the answer's subject.
    task = body.get("follow_task_id") or body.get("publication_task_id") or body.get("task_id")
    if outcome_of(body) != "PENDING" or task_state(body) in WAIT_EXITS or not (trial or task):
        return body
    document = (
        {"operation": "FEATURE_TRIAL_READBACK", "feature_trial_id": trial}
        if trial
        else {"operation": "STATUS", "task_id": task}
    )

    # Keep --from's selection only for the same Task/trial, never a promoted child.
    selected = body.get("read_request")
    kept_read = (
        {"read_request": selected}
        if isinstance(selected, dict)
        and str(selected.get("feature_trial_id" if trial else "task_id")) == str(trial or task)
        else {}
    )

    def final(current: dict[str, Any], kind: str, **extra: Any) -> dict[str, Any]:
        """The last read, with the admission, its next requests and the event it ended on."""
        return _capped(
            {
                **current,
                **kept_read,
                "admission": body,
                # What only its agent can say stands at the head, before what the end says.
                **(
                    {"detail": " ".join(filter(None, (body["detail"], current.get("detail"))))}
                    if body.get("not_given")
                    else {}
                ),
                **(
                    {"next_requests": body["next_requests"]}
                    if not current.get("next_requests") and body.get("next_requests")
                    else {}
                ),
                "wait_event": wait_event(
                    kind,
                    document,
                    prefix=_entry_of(client),
                    task_id=None if trial else str(task),
                    feature_trial_id=trial,
                    lifecycle=task_state(current),
                    verified_stage_count=current.get("verified_stage_count")
                    if kind == "STAGE_VERIFIED"
                    else None,
                ),
                **extra,
            }
        )

    if deadline is None:
        deadline = _deadline(max_wait)
    held = int(body.get("verified_stage_count") or 0)
    # Say once: this call is the wait, never poll.
    receipt(client, body, document)
    delay, last, current, began, moved = 0.25, None, body, 0.0, False
    parts: frozenset[str] | None = None  # the parts of the preview last said
    # The Host answers a wait at once when the Task already offers the awaited request.
    awaited = {} if trial or until_offer is None else {"awaited_request": until_offer}
    # An incident open when the follow began is not news; a new one wakes it (GY2, WK).
    known = (body.get("incident") or {}).get("key")

    def follow_once() -> dict[str, Any] | None:
        """One read and its verdict: the follow's last answer, or None while it goes on."""
        nonlocal client, current, last, began, moved, parts, known
        # A Task's status waits on the Host for the Task to move on (N8); a trial is polled.
        remaining = deadline - time.monotonic()
        request = (
            document
            if trial or remaining < 0.1
            else {**document, "wait_seconds": round(min(20.0, remaining), 3), **awaited}
        )
        began = time.monotonic()
        previous_client = client
        client, read = _read_through_restarts(client, request, deadline)
        if read is None:
            return final(current, "MAX_WAIT_REACHED", wait_status="MAX_WAIT_TASK_CONTINUES")
        if read.get("failure_code") == "local_client.connection_lost_task_may_still_run":
            return {**read, "admission": body}
        if rebind is not None and client is not previous_client:
            rebind(client)
        current = read
        state = (
            (
                current.get("state"),
                [(s.get("step"), s.get("state")) for s in current.get("steps", [])],
            )
            if trial
            else (
                current.get("lifecycle"),
                current.get("verified_stage_count"),
                current.get("total_stage_count"),
            )
        )
        stage = current.get("current_stage")
        progress = current.get("progress") or {}
        if progress.get("candidates"):  # a preparation's listings, said as each chunk lands
            stage = (stage, f"{progress.get('raw_ready') or 0} of {progress['candidates']}")
        shown = current.get("preview")
        if isinstance(shown, dict) and (state, stage) != last:
            # A preparation's observation shows what the person can already see, its universe
            # and then its preliminary market view, as the CLI draws an answer; STATUS keeps
            # only the request.
            try:
                shown = compact_display(client.request(shown))
            except LocalResearchClientError as error:
                if str(error) not in RECONNECT:
                    raise  # a lost Host is the next status read's to ride out
            # Said again only once it shows a part it lacked (the market view after the
            # universe): a chunk that only adds listings says its count, so the follow's
            # answer stays one an agent reads whole.
            data = shown.get("data")
            data = data if isinstance(data, dict) else {}
            shows = frozenset(k for k, v in data.items() if v not in (None, [], {}))
            shown, parts = (None, parts) if shows and shows == parts else (shown, shows)
        moved, last = _said(document, state, stage, last, shown), (state, stage)
        # A review to decide, a Task to recover or a deferral waits on a request, not on this
        # waiter.
        if (exit_event := WAIT_EXITS.get(task_state(current) or "")) is not None:
            return final(current, exit_event)
        incident = current.get("incident") or {}
        if incident.get("key") and incident["key"] != known:
            if _incident_before_run(incident, run_sent_at):
                known = incident["key"]
            else:
                return final(current, "INCIDENT")
        if outcome_of(current) != "PENDING":
            return final(current, "ENDED" if outcome_of(current) == "OK" else "STOPPED")
        if until_offer is not None and until_offer in offered_requests(current):
            return current
        if each_stage and int(current.get("verified_stage_count") or 0) > held:
            return final(current, "STAGE_VERIFIED")
        return None

    while (ended := follow_once()) is None and deadline - time.monotonic() > 0:
        if trial:
            _sleep_before_read(delay, deadline)
            delay = min(delay * 2, 1.0)
        elif not moved:  # a Host that answers at once, not after its wait, is not read again
            spaced(began, deadline)
    if ended is not None:
        return ended
    return final(current, "MAX_WAIT_REACHED", wait_status="MAX_WAIT_TASK_CONTINUES")


def _said(
    document: dict[str, Any],
    state: object,
    stage: object,
    last: object,
    preview: dict[str, Any] | None = None,
) -> bool:
    """Say on stderr that a followed Task moved; whether it did. A preparation's stage comes
    with its listings loaded so far (`(stage, "k of N")`), said as listings loaded, preliminary,
    and each of its observations with its preview as read then."""
    if (state, stage) == last:
        return False
    said: dict[str, Any] = {"follow": document, "state": state, "current_stage": stage}
    if isinstance(stage, tuple):
        said["current_stage"], loaded = stage
        said["listings_loaded"] = f"{loaded} listings loaded; preliminary"
    if preview:
        said["preview"] = preview
    _write_progress(said)
    return True


def _wakes(message: dict[str, Any], me: str | None, mine: set[str]) -> bool:
    """Whether a goal's message wakes this waiter: one addressed to it, a reply to one it
    sent, or one addressed to no one; never its own, nor one between two other agents. A waiter
    whose session is unknown wakes on every new message, as before."""
    if me is None:
        return True
    if message.get("agent_id") == me:
        return False
    recipient = message.get("recipient_id")
    if recipient is not None:
        return bool(recipient == me)
    reply = message.get("reply_to")
    return reply is None or reply in mine


def _filed(message: dict[str, Any]) -> bool:
    """A Conversation row filed as an observation, not a product request's own row."""
    return message.get("input_channel") != "PRODUCT_OPERATION"


def _goal_wake_refused(client: LocalResearchClient, goal_id: str) -> dict[str, Any]:
    """A Codex wake follows one Task, never a goal: refused by name, each of the goal's
    unfinished Tasks offered for its own wake (WAKE)."""
    current = client.request({"operation": "GOAL_NARRATIVE", "goal_id": goal_id})
    if current.get("status") == "REFUSED":
        return current
    code = "local_client.codex_notify_needs_task"
    refusal = client_refusal(code)
    _, thread = _wake_session()
    prefix = _entry_of(client)
    offered: dict[str, Any] = {}
    for task in current.get("record", {}).get("tasks", []):
        if outcome_of({"lifecycle": task["state"]}) == "PENDING":
            read: dict[str, object] = {"operation": "STATUS", "task_id": task["task_id"]}
            offered[f"wake:{task['task_id']}"] = {
                "operation": "WAKE_REGISTER",
                "task_id": task["task_id"],
                "wake_thread": thread,
                "wake_read": command(read, prefix=prefix),
            }
    return {
        "status": "REFUSED",
        "failure_code": code,
        "detail": refusal.detail,
        "next_action": refusal.next_action,
        "next_requests": {**offered, "goal": {"operation": "GOAL_SHOW", "goal_id": goal_id}},
    }


def _wait_for_goal(
    client: LocalResearchClient, goal_id: str, max_wait: float | None
) -> dict[str, Any]:
    """Wait for a goal's next Task to end or need a decision, its next message for this waiter
    (the session running the command; an accepted answer wakes its lead, never a message
    between two others; a request's own row wakes no one, its Task does), or its close."""
    me = agent_provenance_headers(cli_invocation.environment()).get(AGENT_SESSION_HEADER)
    document = {"operation": "GOAL_NARRATIVE", "goal_id": goal_id}
    read = {"operation": "GOAL_SHOW", "goal_id": goal_id}
    deadline = _deadline(max_wait)
    client, current = _read_through_restarts(client, document, deadline)
    prefix = _entry_of(client)
    if current is None:
        return {
            "wait_status": "MAX_WAIT_TASK_CONTINUES",
            "wait_event": wait_event("MAX_WAIT_REACHED", read, prefix=prefix, goal_id=goal_id),
        }
    if current.get("status") == "REFUSED":
        return current
    # Each Task's state as last seen: a Task that recovered and stopped again is news, as
    # its first stop was (a set of first states slept through the second).
    seen = {t["task_id"]: t["state"] for t in current["record"]["tasks"]}
    heard = {m["observation_id"] for m in current["record"]["conversation"] if _filed(m)}
    while current.get("state") == "OPEN":
        conversation = current["record"]["conversation"]
        mine = {str(m.get("message_id")) for m in conversation if me and m.get("agent_id") == me}
        for message in conversation:
            if (
                _filed(message)
                and message["observation_id"] not in heard
                and _wakes(message, me, mine)
            ):
                return {
                    **current,
                    "wait_event": wait_event(
                        "MESSAGE",
                        read,
                        prefix=prefix,
                        goal_id=goal_id,
                        message_kind=message.get("message_kind"),
                        message_id=message.get("message_id"),
                        sender=message.get("agent_id"),
                        recipient=message.get("recipient_id"),
                    ),
                }
        for task in current["record"]["tasks"]:
            # Each Task's state as the Task waiter reads it: a decision or a deferral waits on a
            # request, and one that ended or stopped (BLOCKED among them) ends the
            # wait.
            state = task["state"]
            outcome = outcome_of({"lifecycle": state})
            settled = state in WAIT_EXITS or outcome != "PENDING"
            if settled and seen.get(task["task_id"]) != state:
                return {
                    **current,
                    "wait_event": wait_event(
                        WAIT_EXITS.get(state) or ("ENDED" if outcome == "OK" else "STOPPED"),
                        {"operation": "STATUS", "task_id": task["task_id"]},
                        prefix=prefix,
                        goal_id=goal_id,
                        task_id=task["task_id"],
                        lifecycle=task["state"],
                    ),
                }
        seen.update({t["task_id"]: t["state"] for t in current["record"]["tasks"]})
        if deadline - time.monotonic() <= 0:
            return {
                **current,
                "wait_status": "MAX_WAIT_TASK_CONTINUES",
                "wait_event": wait_event("MAX_WAIT_REACHED", read, prefix=prefix, goal_id=goal_id),
            }
        # The Host answers once the goal moves on from the mark last read (a message, a Task's
        # state, a revision), or at its long poll's end.
        moved = {**document, "wait_seconds": HOST_WAIT, "goal_seen": current["narrative_mark"]}
        client, again = _read_through_restarts(client, moved, deadline)
        if again is not None:
            if again.get("status") == "REFUSED":
                return again
            current = again
    return {
        **current,
        "wait_event": wait_event("GOAL_CLOSED", read, prefix=prefix, goal_id=goal_id),
    }


def _wake_session() -> tuple[str, str]:
    """The calling app and its own session, for the Host's exact-thread reach probe."""
    environ = cli_invocation.environment()
    session = agent_session(environ)
    if session is None:  # older shells can carry two session variables without a named sender
        legacy = agent_session_values(environ).get(LEGACY_BINDING_APP, "").strip()
        if legacy:
            session = (LEGACY_BINDING_APP, legacy)
    if session is None or not agent_app(session[0]).supports_wake:
        raise LocalResearchClientError("local_client.codex_queue_unavailable")
    return session


_UNIT_NAME = re.compile(r"[^A-Za-z0-9_-]+")


def _flow_allowance(deadline: float, document: dict[str, Any], *, repeated: bool = False) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        expired = LocalResearchClientError(
            "local_client.road_wait_expired" if repeated else "local_client.flow_deadline"
        )
        expired.transport_request = document
        raise expired
    return remaining


_ROAD_REQUEST: ContextVar[bool] = ContextVar("road_request", default=False)
_ROAD_REPEAT: Final = READ_OPERATIONS | {"EXPERIMENT_PLAN", "PLAN", "WORKSPACE_PREPARE_PLAN"}
_SENT_AGAIN: Final = _ROAD_REPEAT | {"RESEARCH_UPDATE_PLAN", "RESEARCH_UPDATE_RUN"}
"""What a reader sends again when its answer was late: what changes nothing, and a dated update's
plan and run, which read or join the one already sent."""
_ROAD_RETRY_PAUSE: Final = 2.0
_ROAD_RETRY_PAUSE_CAP: Final = 30.0


_PROGRESS_REFERENCE: Final = re.compile(r"[A-Za-z0-9_:-]{1,64}")


def _progress_reference(value: object) -> str | None:
    """An issued Task or road selector safe to show whole on a short progress line."""
    return value if isinstance(value, str) and _PROGRESS_REFERENCE.fullmatch(value) else None


@dataclass
class _Chain:
    """One verb's requests and Task waits under one deadline, until its first stop."""

    client: LocalResearchClient
    name: str
    deadline: float
    steps: list[dict[str, Any]] = field(default_factory=list)
    person_questions: list[dict[str, Any]] = field(default_factory=list)
    wake: tuple[str, str] | None = None
    """The Codex thread and this verb's rerun, sent when its first running Task ends; None once
    the Host answers that it cannot queue to that thread, and the chain waits in the turn."""
    receipt: _FollowReceipt = _follow_receipt
    followed_answer: dict[str, Any] | None = None
    ended_to_ask: bool = False
    """Whether a first use's wait ended with its opening questions, before its cap."""

    def progress(
        self, step: str, operation: str, task_id: object, *, outcome: Outcome | None = None
    ) -> None:
        """Print this flow's change without echoing an unbounded first-use selector."""
        _write_progress(
            {
                "flow": self.name,
                "step": step,
                "operation": operation,
                "task_id": _progress_reference(task_id) if self.name == "first_use" else task_id,
                **({"outcome": outcome} if outcome is not None else {}),
            }
        )

    def send(self, step: str, document: dict[str, Any]) -> dict[str, Any]:
        _flow_allowance(self.deadline, document)
        if document.get("task_id"):
            self.receipt(self.client, None, {"operation": "STATUS", "task_id": document["task_id"]})
        operation = document["operation"]
        request_wait = getattr(self.client, "timeout", DEFAULT_HTTP_WAIT_SECONDS)
        delay = _ROAD_RETRY_PAUSE
        repeated = False
        while time.monotonic() < self.deadline:
            self.progress(step, operation, document.get("task_id"))
            bounded = _ROAD_REQUEST.set(True)
            try:
                timeout = min(
                    request_wait,
                    _flow_allowance(self.deadline, document, repeated=repeated),
                )
                body = self.client.request(document, timeout=timeout)
            except LocalResearchClientError as error:
                if str(error) != DELIVERY_LOST or operation not in _ROAD_REPEAT:
                    raise
                repeated = True
                _sleep_before_read(delay, self.deadline)
                delay = min(delay * 2, _ROAD_RETRY_PAUSE_CAP)
            else:
                break
            finally:
                _ROAD_REQUEST.reset(bounded)
        else:
            expired = LocalResearchClientError(
                "local_client.road_wait_expired" if repeated else "local_client.flow_deadline"
            )
            expired.transport_request = document
            raise expired
        sent = {"step": step, "sent": document.get("operation"), "outcome": outcome_of(body)}
        self.steps.append(sent | ({"task_id": body["task_id"]} if body.get("task_id") else {}))
        return body

    def stop(self, step: str, body: dict[str, Any]) -> dict[str, Any]:
        return {**body, self.name: {"stopped_at": step, "steps": self.steps}}

    def _rebind(self, client: LocalResearchClient) -> None:
        self.client = client

    def followed(
        self,
        step: str,
        body: dict[str, Any],
        *,
        until_offer: str | None = None,
        at_once: bool = False,
    ) -> dict[str, Any] | None:
        """Follow an admitted Task to its end or to a specified request it offers; ``at_once``
        reads it once and answers as the cap does."""
        if outcome_of(body) != "PENDING":
            return None if outcome_of(body) == "OK" else self.stop(step, body)
        if self.wake is not None and body.get("task_id") and task_state(body) not in WAIT_EXITS:
            self.receipt(self.client, body, {"operation": "STATUS", "task_id": body["task_id"]})
            # A Codex turn ends its children: the Host holds the wake; its re-run reuses each step.
            thread, read = self.wake
            registered = self.send(
                step + "_wake",
                {
                    "operation": "WAKE_REGISTER",
                    "task_id": str(body["task_id"]),
                    "wake_thread": thread,
                    "wake_read": read,
                    # The wake also comes at the request this chain goes on from.
                    **({"awaited_request": until_offer} if until_offer else {}),
                },
            )
            if registered.get("next_action") != "WAIT_IN_THE_TURN":
                return self.stop(step, registered)
            # The Host cannot queue to this thread: this Task and every later step are waited in
            # the turn, as its answer says, so the verb goes on to its own first stop.
            self.wake = None
        # The chain's own deadline bounds the follow; no --max-wait is re-derived from it.
        ended = _follow(
            self.client,
            body,
            None,
            deadline=time.monotonic() if at_once else self.deadline,
            receipt=self.receipt,
            rebind=self._rebind,
            until_offer=until_offer,
        )
        finished, outcome = step + "_task", outcome_of(ended)
        self.steps.append({"step": finished, "sent": "STATUS", "outcome": outcome})
        if self.name == "first_use":
            self.progress(finished, "STATUS", body.get("task_id"), outcome=outcome)
        self.followed_answer = ended
        if outcome == "OK" or (
            until_offer is not None
            and outcome == "PENDING"
            and until_offer in offered_requests(ended)
        ):
            return None
        return self.stop(step, ended)

    @staticmethod
    def offered(body: dict[str, Any], name: str) -> dict[str, Any] | None:
        request = offered_requests(body).get(name)
        return None if not isinstance(request, dict) or choices(request) else dict(request)

    def bundle(
        self,
        step: str,
        request: dict[str, Any],
        directory: Path,
        *,
        collection: Path | None = None,
        retries: bool = False,
    ) -> dict[str, Any]:
        """Prepare the specialist's files, locator and scoped submit command."""
        document = _chosen(_request_fields(request, {"bundle_directory": str(directory)}))
        target = _bundle_directory(document, collection=collection)
        body = self.send(step, document)
        if outcome_of(body) != "OK" or target is None:
            return body
        if collection is not None and (parts := body.get("parts")):
            marker = json.dumps({"workspace": str(self.client.workspace.resolve())}) + "\n"
            folders = [target / f"part-{number:02}" for number in range(1, len(parts) + 1)]
            if any(
                Path(part["bundle_directory"]) != folder
                for part, folder in zip(parts, folders, strict=True)
            ):
                raise LocalResearchClientError("local_client.bundle_response_invalid")
            _bundle_output(target, {BUNDLE_WORKSPACE: marker, **{p.name: None for p in folders}})
            self._mark_bundle_collection(collection)
            self._mark_bundle_collection(target)
            return {
                "parts": [
                    {
                        **self._write_prepared_bundle(folder, part),
                        "analyst_parent": str(target),
                    }
                    for folder, part in zip(folders, parts, strict=True)
                ]
            }
        if not body.get("files"):
            return body
        if collection is not None:  # before its first bundle, by which a stopped write is known
            self._mark_bundle_collection(collection)
        return self._write_prepared_bundle(target, body, retries=retries)

    def _mark_bundle_collection(self, directory: Path) -> None:
        marker = directory / BUNDLE_WORKSPACE
        if not marker.exists():
            directory.mkdir(parents=True, exist_ok=True)
            marker.write_bytes(
                (json.dumps({"workspace": str(self.client.workspace.resolve())}) + "\n").encode()
            )

    def _write_prepared_bundle(
        self, target: Path, body: dict[str, Any], *, retries: bool = False
    ) -> dict[str, Any]:
        written = _write_bundle(
            target, body, self.client.workspace, prefix=_entry_of(self.client), retries=retries
        )
        keys = ("status", "index", "files", "answer_file", "submit_command", "submit_arguments")
        binding = (
            {"bundle_reference": written["bundle_reference"]}
            if "bundle_reference" in written
            else {}
        )
        # The Host's measure of an Analyst brief, so the road packs briefs into Analysts.
        measured = ("read_through", "analyst_tokens")
        return {
            **{k: written.get(k) for k in keys},
            **binding,
            **{k: written[k] for k in measured if k in written},
            "bundle_directory": written.get("bundle_directory", str(target)),
        }

    def bundles(self, current: dict[str, Any], root: Path) -> list[dict[str, Any]] | dict[str, Any]:
        """Validate and continue the prepared review's exact Analyst collection."""
        requests = analyst_bundle_requests(current)
        units = {
            name: name.removeprefix("analyst_bundle").lstrip("_") or "book" for name in requests
        }
        progress = current.get("coverage_progress") or {}
        known_units = {
            row["unit_id"]
            for row in progress.get("units", ())
            if row.get("state") in {"PREPARED", "ANALYZED", "REVIEWED"}
        }
        expected: dict[str, str | None] = {
            "analyst-" + _UNIT_NAME.sub("-", unit): None for unit in (*units.values(), *known_units)
        }
        expected[BUNDLE_WORKSPACE] = (
            json.dumps({"workspace": str(self.client.workspace.resolve())}) + "\n"
        )
        if requests:
            _bundle_output(root, expected)
        bundles: list[dict[str, Any]] = []
        for name, request in requests.items():
            unit = units[name]
            written = self.bundle(
                "analyst_bundle",
                request,
                root / ("analyst-" + _UNIT_NAME.sub("-", unit)),
                collection=root,
            )
            if parts := written.get("parts"):
                bundles.extend({"unit": unit, **part} for part in parts)
            elif "answer_file" not in written:
                return self.stop("analyst_bundle", written)
            else:
                bundles.append({"unit": unit, **written})
        return bundles


def _codex_queue_thread(chain: _Chain) -> str:
    """This Codex session's thread, once the Host can queue a line to it; refused otherwise."""
    from alphalattice.interface.local_application.native_bridge import (  # lazy: Codex wakes only
        codex_command,
        codex_queue_readiness,
    )

    host, thread = _wake_session()
    observer = chain.send("notify", {"operation": "ACTIVITY_LIST"}).get("observer", {})
    path = codex_command(host=host)[0]
    ready = codex_queue_readiness(path, host=host) if path else observer.get("codex_queue", {})
    if not ready.get("present"):
        raise LocalResearchClientError("local_client.codex_queue_unavailable")
    return thread


def _chain(client: LocalResearchClient, args: argparse.Namespace, name: str) -> _Chain:
    deadline = _deadline(args.max_wait)
    chain = _Chain(
        client, name, deadline, receipt=getattr(args, "_follow_receipt", _follow_receipt)
    )
    if (thread := _wake_thread(chain, args)) is not None:
        chain.wake = thread, _rerun(_entry_of(client), args)
    return chain


def _rerun(
    prefix: tuple[str, ...],
    args: argparse.Namespace,
    *,
    continuation: dict[str, Any] | None = None,
    save_answer: bool = False,
) -> str:
    """Rerun the verb with its controls, a fresh output path and its admitted continuation."""
    verb = AGENT_COMMANDS[args.command]
    line = list(verb.words)
    for flag, name in (*verb.fields, ("--max-wait", "max_wait"), ("--notify", "notify")):
        value = (continuation or {}).get(name, getattr(args, name, None))
        if isinstance(value, bool):  # a switch, named only when on
            line += [flag] if value else []
            continue
        for each in value if isinstance(value, list) else [] if value is None else [value]:
            line += [flag, str(Path(each).resolve() if isinstance(each, Path) else each)]
    if output := getattr(args, "output", None):
        line += ["--output", str(_next_output(output))]
    elif save_answer:
        line += ["--output", str(cli_invocation.unused_answer())]
    return join([*prefix, *line], shell(), native=args.command == "first-use")


def _first_use_resume(
    client: LocalResearchClient,
    args: argparse.Namespace,
    *,
    package: str | None = None,
    save_answer: bool = False,
) -> str:
    """Keep the caller's line, advancing its package or output only when needed."""
    output = getattr(args, "output", None)
    if package is None and not (output or save_answer) and (line := LINE_AGAIN.get()()):
        return line
    if replay := getattr(args, "replay_line", None):
        words = list(replay)
        if goal := getattr(client, "goal", None):
            replace_line_option(words, "--goal", goal, add_missing=True)
        if package is not None:
            replace_line_option(words, "--package", package, add_missing=True)
        if output or save_answer:
            path = _next_output(output) if output else cli_invocation.unused_answer()
            replace_line_option(words, "--output", str(path), add_missing=True)
        return join([*cli_contract.command_prefix(), *words], shell(), native=True)
    continuation = {"strategy_package_id": package} if package is not None else None
    prefix = _entry_of(client)
    timeout = getattr(args, "request_timeout", DEFAULT_HTTP_WAIT_SECONDS)
    if timeout != DEFAULT_HTTP_WAIT_SECONDS:
        prefix = (*prefix, "--request-timeout", str(timeout))
    return _rerun(prefix, args, continuation=continuation, save_answer=save_answer)


def _next_output(output: str | Path) -> Path:
    """The first free `<name>.wake<n><suffix>` after ``output``, which may be one already."""
    path = Path(output).resolve()
    stem, number = path.stem, 1
    if (found := re.fullmatch(r"(.+)\.wake(\d+)", stem)) is not None:
        stem, number = found.group(1), int(found.group(2)) + 1
    while (following := path.with_name(f"{stem}.wake{number}{path.suffix}")).exists():
        number += 1
    return following


_EVIDENCE_ROAD: Final = "evidence-review"
"""The Host's registered review road, which `strategy-book review` and `review continue` run."""


def _wake_thread(chain: _Chain, args: argparse.Namespace) -> str | None:
    """With `--notify codex-queue`, this Codex thread once the Host can queue to it; refused
    before any work otherwise."""
    if getattr(args, "notify", None) != "codex-queue":
        return None
    return _codex_queue_thread(chain)


def road_run(
    client: LocalResearchClient,
    document: dict[str, Any],
    deadline: float,
    *,
    wake_thread: str | None = None,
    flow: str | None = None,
) -> dict[str, Any]:
    """`road run`: the road's answer at its next checkpoint, read in bounded reads.

    The first read approves, joins or decides as the document says; each later one names the
    road as the last answer's run request does, through a Host restart, until an answer other
    than STILL_RUNNING or the wait's cap. With a Codex `wake_thread`, the Host holds the road's
    wake for it and the one read returns at once."""
    announced = None

    def announce(run: dict[str, Any]) -> None:
        nonlocal announced
        road = _progress_reference(run.get("road_id"))
        if flow is None or road is None or road == announced:
            return
        resume: dict[str, Any] = {"operation": "ROAD_RUN", "road_id": road}
        checkpoint = run.get("road_checkpoint")
        if type(checkpoint) is int and 0 < checkpoint < 2**63:
            resume["road_checkpoint"] = checkpoint
        _write_progress(
            {
                "flow": flow,
                "step": "review_road",
                "operation": "ROAD_RUN",
                "road_id": road,
                "next_requests": {"run": resume},
            }
        )
        announced = road

    announce(document)
    if wake_thread is not None:
        wake = {**document, "wake_thread": wake_thread}
        reply = client.request(wake, timeout=_flow_allowance(deadline, wake))
        if flow is not None and (run := _Chain.offered(reply, "run")):
            announce(run)
        return reply
    if (bound := document.pop("wait_seconds", None)) is not None:  # `--wait-seconds`: its own cap
        deadline = min(deadline, time.monotonic() + float(bound))
    body: dict[str, Any] | None = None
    # Each read leaves its reply margin inside the time left; once only the margin is left, one
    # bounded read waits out the rest, so a checkpoint published inside the bound is returned.
    margin = min(_POLL_MARGIN, (deadline - time.monotonic()) / 2)
    while (left := deadline - time.monotonic()) > 0:
        last = left <= margin
        request = {
            **document,
            "wait_seconds": round(left if last else min(HOST_WAIT, left - margin), 3),
        }
        read_by = deadline if last else deadline - margin
        client, read = _read_through_restarts(client, request, read_by, margin=margin)
        if read is None:
            break
        if read.get("failure_code") == "local_client.connection_lost_task_may_still_run":
            return read
        body = read
        if flow is not None and (run := _Chain.offered(body, "run")):
            announce(run)
        if body.get("status") != "STILL_RUNNING":
            return body
        document = dict(body["next_requests"]["run"])
        if last:
            break
    if body is None:
        return {
            "status": "STILL_RUNNING",
            "wait_status": "MAX_WAIT_REACHED",
            **document,
            "next_requests": {"run": document},
        }
    return {**body, "wait_status": "MAX_WAIT_REACHED"}


def _review_steps(client: LocalResearchClient, args: argparse.Namespace) -> dict[str, Any]:
    """`strategy-book review`: the review road on a book or a date's positions, approved or
    joined on these arguments and run on the Host to its next checkpoint."""
    root = Path(args.bundle_root).resolve()
    given = {
        "strategy_package_id": str(args.strategy_package_id),
        "bundle_directory": str(root),
        "update_task_id": getattr(args, "update_task_id", None),
        "evidence_as_of": getattr(args, "evidence_as_of", None),
        "preparation_binding_hash": getattr(args, "preparation_binding_hash", None),
        "cro_directory": None
        if (cro := getattr(args, "cro_root", None)) is None
        else str(Path(cro).resolve()),
    }
    whole_references(given, client.workspace)
    deadline = _deadline(args.max_wait)
    document = {
        "operation": "ROAD_RUN",
        "road": _EVIDENCE_ROAD,
        "road_inputs": {name: value for name, value in given.items() if value is not None},
    }
    try:
        _bundle_output(root, {})
    except LocalResearchClientError as error:
        if str(error) != "local_client.bundle_directory_exists":
            raise
        # Only an open review road bound to this folder for this same review is continued
        # there: each selector given (package, update, Evidence cutoff, preparation binding)
        # is the road's own. Any other binding keeps the new-folder recovery.
        chain = _Chain(client, "book_review", deadline)
        located = chain.send("locate_review", _review_folder_request(root))
        bound = located.get("road_inputs") or {}
        selectors = (
            "strategy_package_id",
            "update_task_id",
            "evidence_as_of",
            "preparation_binding_hash",
        )
        if (
            outcome_of(located) != "OK"
            or not located.get("road_id")
            or located.get("ended")
            or any(bound.get(name) != given[name] for name in selectors if given[name])
        ):
            raise
        document = {"operation": "ROAD_RUN", "road_id": str(located["road_id"])}
        if given["cro_directory"] is not None:
            document["road_inputs"] = {"cro_directory": given["cro_directory"]}
    thread = _wake_thread(_Chain(client, "book_review", deadline), args)
    answer = road_run(client, document, deadline, wake_thread=thread)
    checkpoint = answer.get("checkpoint")
    if answer.get("status") != "REFUSED" or not isinstance(checkpoint, dict):
        return answer
    # The book review reports the Evidence owner's stop and keeps the Road's recovery handle.
    return {
        **answer,
        **{key: checkpoint[key] for key in ("status", "next_action") if key in checkpoint},
        "next_requests": {**(checkpoint.get("next_requests") or {}), **answer["next_requests"]},
    }


FIRST_USE_REVIEW: Final = "output/first-use/review"
"""The first use's review folder, under its workspace: the Host's own road names it, so the
agent's run of the same road joins it."""


def first_use_review(
    package: str, folder: str | None = None, *, book: str | None = None, update: str | None = None
) -> dict[str, Any]:
    """A first use's review road: the Host's, on the activated book (`book`, its run's Task),
    approved at the activation and handed the date's update once admitted; or, where the Host
    started none (the network not allowed), the agent's own on the date's update. Its bundles go
    to the folder the activation named (`first-use prepare --dir`), else to the first use's own."""
    inputs = {
        "strategy_package_id": package,
        "bundle_directory": folder or FIRST_USE_REVIEW,
        **({"book_task_id": book} if book else {}),
        **({"update_task_id": update} if update else {}),
    }
    return {"operation": "ROAD_RUN", "road": _EVIDENCE_ROAD, "road_inputs": inputs}


def delegated_preparation(
    chain: _Chain, args: argparse.Namespace, found: ReviewSubject, *, packs: bool = True
) -> ReviewPreparation | dict[str, Any]:
    """The review's preparation, taking each Evidence step the Host offers under the first use's
    delegation and preparing again, each step once: the install the delegation names, then the
    default consent it gives. Outside a delegation the Host offers neither, so the preparation's
    stop is the answer, as it is to the agent. With `packs`, an install downloads its retrieval
    packs first (the agent's own process); the Host's road passes False, since its walk runs no
    child: its install waits on its Task and refuses by name if a pack is missing."""
    ready = review_preparation(chain, args, found)
    taken: set[str] = set()
    while isinstance(ready, dict):
        offer = evidence_offer(ready)
        if offer is None or offer[0] in taken:
            break
        taken.add(offer[0])
        if (ended := evidence_step(chain, *offer, packs=packs)) is not None:
            return ended
        ready = review_preparation(chain, args, found)
    return ready


def _reviewed(chain: _Chain, args: argparse.Namespace, package: str, root: Path) -> dict[str, Any]:
    """The review's preparation on `chain`: a book or a date's Evidence to its Analyst bundles."""
    found = review_subject(chain, args, package)
    if isinstance(found, dict):
        return found
    ready = review_preparation(chain, args, found)
    if isinstance(ready, dict):
        return ready
    return review_prepared(
        chain,
        root=root,
        readback=found.readback,
        package=package,
        update=found.update,
        subject=found.subject,
        preview=ready.preview,
        current=ready.current,
        prepared=ready.prepared,
        resuming=ready.resuming,
    )


def evidence_offer(stopped: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
    """The Evidence step a stopped preparation offers the agent: the authority's install (its
    issuers named by the Host) where the Host names the caller's current first-use delegation
    beside it, else the default consent its source ways offer only under that delegation. An
    install offered without one stays the person's."""
    install = (stopped.get("next_requests") or {}).get("install")
    if (
        isinstance(install, dict)
        and install.get("operation") == "EVIDENCE_INSTALL"
        and stopped.get("delegation")
    ):
        return "evidence_install", install
    consent = ((stopped.get("source_ways") or {}).get("next_requests") or {}).get("consent")
    if isinstance(consent, dict) and consent.get("operation") == "EVIDENCE_CONSENT_SET":
        return "evidence_consent", consent
    return None


def evidence_step(
    chain: _Chain, step: str, request: dict[str, Any], *, packs: bool = True
) -> dict[str, Any] | None:
    """Send an offered Evidence step, an install after its packs (`packs`) and followed to its
    Task's end; None when it succeeded, else the stop."""
    if step == "evidence_install" and packs and (refused := _retrieval_packs(chain, request)):
        return refused
    sent = chain.send(step, request)
    ended = chain.followed(step, sent)
    chain.followed_answer = None
    return ended


RETRIEVAL_PACK_SETUP: Final = "alphalattice.control.product_host.composition.retrieval_pack_setup"
"""The retrieval packs' installer, the setup's `pack` step: its store boundary and refusals."""


def _retrieval_packs(chain: _Chain, install: dict[str, Any]) -> dict[str, Any] | None:
    """The retrieval store's packs an install binds, by their installer's own command within
    the road's allowance; None when installed, else its refusal, with its way on, as the stop.

    The installer decides which packs verify: a verified pack returns with no download, and a
    missing or altered file is fetched again.

    The download is the setup's, which the delegation that names the install lets the agent
    take. Its child is stopped at the road's deadline, which ends the call as any request's
    does; every file already verified is kept, so the next call continues it.
    """
    from alphalattice.capabilities.domain_contracts import spawn  # lazy: an Evidence install
    from alphalattice.capabilities.knowledge.model_store import RETRIEVAL_STORE  # lazy: its recipe

    command = [
        sys.executable,
        "-m",
        RETRIEVAL_PACK_SETUP,
        "--install",
        RETRIEVAL_STORE,
        "--network",
    ]
    try:
        done = spawn.run(
            command,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=_flow_allowance(chain.deadline, install),
        )
    except subprocess.TimeoutExpired as error:
        expired = LocalResearchClientError("local_client.flow_deadline")
        expired.transport_request = install
        raise expired from error
    printed = "\n" + done.stdout  # its progress lines, then its answer's object
    try:
        answer = json.loads(printed[printed.index("\n{") :])
    except ValueError:
        answer = {
            "status": "REFUSED",
            "failure_code": f"model_store.install_interrupted:exit_{done.returncode}",
        }
    chain.steps.append(
        {
            "step": "retrieval_packs",
            "sent": None,
            "outcome": "OK" if done.returncode == 0 else "REFUSED",
        }
    )
    return None if done.returncode == 0 else chain.stop("retrieval_packs", answer)


@dataclass(frozen=True, slots=True)
class ReviewSubject:
    """What a review reads Evidence for: a book's report or a date's published positions."""

    readback: dict[str, Any]
    subject: dict[str, Any]
    update: str | None


@dataclass(frozen=True, slots=True)
class ReviewPreparation:
    """A review's Evidence preparation once its Task has ended, with the offers it left."""

    preview: dict[str, Any]
    prepared: dict[str, Any]
    current: dict[str, Any]
    resuming: bool


def review_subject(
    chain: _Chain, args: argparse.Namespace, package: str
) -> ReviewSubject | dict[str, Any]:
    """The review's first step: the book run and its report, or a date's positions; a stop's
    answer when it cannot go on. The Host's evidence-review road runs it as its `book` step."""
    update = getattr(args, "update_task_id", None)
    if update:
        # The date's published positions, bound by their publication's hash.
        read = {"operation": "RESEARCH_UPDATE_READBACK", "task_id": update}
        readback = chain.send("update", read)
        update = read["task_id"]
        said = readback.get("update") or {}
        subject: dict[str, Any] = {
            "update_task_id": update,
            "target_session": said.get("target_session"),
            "review_selector": readback.get("review_selector"),
            **{name: said[name] for name in ("entry_session", "replaced") if name in said},
        }
    else:
        controls = chain.send("controls", {"operation": "CONTROLS", "strategy_package_id": package})
        if outcome_of(controls) != "OK" or not isinstance(controls.get("template"), dict):
            return chain.stop("controls", controls)
        run = chain.send("book", {"operation": "RUN", "spec": controls["template"]})
        if (ended := chain.followed("book", run)) is not None:
            return ended
        return book_of(chain, run.get("task_id"), run.get("result_hash"), run.get("disposition"))
    return ReviewSubject(readback, subject, update)


def book_of(
    chain: _Chain, task: str | None, result_hash: str | None = None, disposition: Any = None
) -> ReviewSubject | dict[str, Any]:
    """A book run's subject: its result and report. A book's Task names no result when it ends;
    the saved results do, by their Task."""
    if task:
        results = chain.send("book_result", {"operation": "RESULTS"})
        result_hash = next(
            (
                row.get("result_hash")
                for row in results.get("results") or []
                if row.get("task_id") == task
            ),
            None,
        )
        if result_hash is None:
            return chain.stop("book_result", results)
    readback = chain.send("book_readback", {"operation": "REPORT", "result_hash": result_hash})
    subject = {
        "task_id": task,
        "result_hash": result_hash,
        "disposition": disposition,
        "review_selector": readback.get("review_selector"),
    }
    return ReviewSubject(readback, subject, None)


def review_preparation(
    chain: _Chain, args: argparse.Namespace, found: ReviewSubject
) -> ReviewPreparation | dict[str, Any]:
    """The review's Evidence step: preview, prepare or resume, and the prepared Task's offers;
    a stop's answer when it cannot go on. The road runs it as its `preparation` step."""
    client, readback = chain.client, found.readback
    preview_request = chain.offered(readback, "evidence_preview")
    if preview_request is None:
        return chain.stop("update" if found.update else "book_readback", readback)
    captured = {
        field: getattr(args, field, None)
        for field in ("evidence_as_of", "preparation_binding_hash")
    }
    preview, prepare = select_preparation(chain, captured, preview_request)
    if prepare is None:
        return chain.stop("evidence_preview", preview)
    resuming = prepare.get("operation") == "STATUS"
    if chain.wake is not None and not resuming:
        continuation = {field: prepare.get(field) for field in captured}
        if not all(continuation.values()):
            raise LocalResearchClientError("local_client.request_invalid")
        chain.wake = (
            chain.wake[0],
            _rerun(_entry_of(client), args, continuation=continuation),
        )
    prepared = chain.send("evidence", prepare)
    pending_preparation = outcome_of(prepared) == "PENDING" and prepared.get("disposition") not in {
        "NOTHING_NEW",
        "NOTHING_FILED",
    }
    if (ended := chain.followed("evidence", prepared)) is not None:
        return ended
    if pending_preparation and chain.followed_answer is not None:
        prepared = chain.followed_answer
    current = prepared
    if resuming or pending_preparation:
        # A status read proves the Task ended. Read its current offers without admitting again.
        current, stopped = read_resumed(chain, prepared, preview_request)
        if stopped is not None:
            return stopped
        if resuming:
            preview = current
        else:
            current = {
                "disposition": "REUSED_EXACT",
                "evidence_as_of": prepared.get("evidence_as_of") or preview.get("evidence_as_of"),
                "next_requests": current["next_requests"],
            }
    return ReviewPreparation(preview, prepared, current, resuming)


def _answer_folders(root: Path, package: str | None) -> list[Path]:
    """The bundles whose answers `review continue` sends, in name order: the folder itself or
    those inside it; none is refused, naming the strategy (`--package`) its offer reads."""
    if (root / "answer.json").is_file():
        return [root]
    if folders := sorted(path for path in root.glob("*") if (path / "answer.json").is_file()):
        return folders
    raise LocalResearchClientError(
        f"local_client.review_answers_missing:{package}"
        if package
        else "local_client.review_answers_missing"
    )


def _review_published(
    chain: _Chain,
    package: str | None,
    evidence: dict[str, Any],
    receipts: list[dict[str, Any]],
) -> dict[str, Any]:
    """A published review: Evidence's state, the PM's view of it (`_pm_view`), its committee
    as the floor stands (to convene, or its report) and, given ``--package``, the activation
    offer."""
    result: dict[str, Any] = {
        "status": "REVIEW_PUBLISHED",
        "remaining_bundles": 0,
        "receipts": receipts,
        "evidence": {
            key: evidence.get(key)
            for key in ("state", "detail", "review", "coverage")
            if key in evidence
        }
        | _pm_view(evidence),
        "steps": chain.steps,
    }
    if package:
        result = _activation_offer(chain, package, result)
    if evidence.get("state") == "REVIEW_PUBLISHED":  # its read says what the date still has
        offered = evidence.get("next_requests") or {}
        result["next_requests"] = {**offered, **result.get("next_requests", {})}
        # the open goal's own last step, and the words of either
        result.update({k: evidence[k] for k in ("next_action", "detail") if evidence.get(k)})
    return result


def _pm_view(evidence: Mapping[str, Any]) -> dict[str, Any]:
    """What a PM's view of a published review gives, from the read that verified it: the CRO's
    route (`disposition`), its completeness, reasons and the reviewed book (its largest holdings
    by exact weight among them), and each risk by its handle, issuers, exposure and inference."""
    view = {
        key: evidence[key]
        for key in ("disposition", "review_state", "reasons", "book")
        if evidence.get(key) is not None
    }
    if cards := evidence.get("issue_cards"):
        named = ("issue_handle", "affected_entities", "exposure_band", "cro_inference")
        view["risks"] = [{key: card.get(key) for key in named} for card in cards]
    return view


def _activation_offer(chain: _Chain, package: str, result: dict[str, Any]) -> dict[str, Any]:
    """A published review's answer with `--package`'s activation offer read and followed."""
    controls = chain.send(
        "activation", {"operation": "CONTROLS", "strategy_package_id": str(package)}
    )
    activation = controls.get("activation")
    offered = (activation or {}).get("next_requests") or {}
    requests = {name: value for name, value in offered.items() if isinstance(value, dict)}
    answer = {**result, "activation": activation, "next_requests": requests}
    if "activate" in offered:
        answer["detail"] = worded("strategy_activation.only_their_yes")
    return answer


def _cro_bundle(chain: _Chain, request: dict[str, Any], root: Path) -> dict[str, Any]:
    """The CRO bundle in the folder named, else in the first retry folder inside it that takes it.

    The Host keeps one bundle per folder. While the folder named holds an earlier attempt's bundle,
    each `retry-N` inside it is asked in turn: one holding this same bundle continues it, one
    holding another is passed, and the first new one takes it, so a retry never invents a folder.
    Only a free name or a real folder is a retry folder: a file or a link (dangling or not) at a
    retry name is passed, so nothing is bound outside the folder named.
    """
    target, n = root, 1
    while (written := chain.bundle("cro_bundle", request, target, retries=target == root)).get(
        "failure_code"
    ) == HELD_BUNDLE:
        n, target = next(
            (k, root / f"retry-{k}") for k in count(n + 1) if _free_or_folder(root / f"retry-{k}")
        )
    return written


def _free_or_folder(path: Path) -> bool:
    """A retry name nothing holds, or a real folder there: never a file or a link."""
    if path.is_symlink() or path.is_junction():
        return False
    return path.is_dir() or not os.path.lexists(path)


def _review_folder_request(folder: Path) -> dict[str, Any]:
    return {"operation": "ROAD_PROPOSE", "road": _EVIDENCE_ROAD, "bundle_directory": str(folder)}


def _review_folder_needs_proof(workspace: Path, directory: Path) -> bool:
    """Keep workspace locators separate from authority to read answer files."""

    try:
        return review_folder_requires_binding(
            directory, workspace, bundle_workspace_location(directory)
        )
    except (OSError, ValueError) as error:
        raise LocalResearchClientError("local_client.bundle_workspace_invalid") from error


def _authorize_bundle_answer(
    client: LocalResearchClient,
    directory: Path,
    deadline: float,
    *,
    located: Mapping[str, Any] | None = None,
) -> None:
    """Require an exact bundle binding before opening the answer."""
    folder = directory.resolve()
    needs_workspace_proof = _review_folder_needs_proof(client.workspace, folder)
    if not needs_workspace_proof and _bundle_binding(client.workspace, folder) is not None:
        return
    if located is None:
        locate = _review_folder_request(folder)
        located = client.request(locate, timeout=_flow_allowance(deadline, locate))
    if located.get("failure_code") == "agent_bundle.answer_settled":
        raise LocalResearchClientError("agent_bundle.answer_settled")
    if located.get("bound_folder") == str(folder) and is_blake3(located.get("bundle_reference")):
        return
    raise LocalResearchClientError(
        "local_client.workspace_context_mismatch"
        if needs_workspace_proof
        else "agent_bundle.not_prepared"
    )


def _continue_steps(client: LocalResearchClient, args: argparse.Namespace) -> dict[str, Any]:
    """`review continue`: on the review road whose checkpoints named these folders, send the
    answers it still awaits from them and run it to its next checkpoint. A named road that has
    ended gives its terminal answer and, when it published a review, that review's exact read.
    A collection outside a road uses the review's own continuation."""
    root = Path(args.bundle_root).resolve()
    chain = _chain(client, args, "review_continue")
    deadline, thread = chain.deadline, _thread(chain)
    cro = getattr(args, "cro_root", None)
    package = args.strategy_package_id
    requires_proof = _review_folder_needs_proof(client.workspace, root)
    located = chain.send("locate_review", _review_folder_request(root))
    if requires_proof and located.get("bound_folder") != str(root):
        raise LocalResearchClientError("local_client.workspace_context_mismatch")
    if outcome_of(located) != "OK":
        return located
    if not located.get("road_id"):
        return review_continue(
            chain,
            root,
            package=package,
            cro_root=None if cro is None else Path(cro).resolve(),
            located=located,
        )
    awaited = [Path(folder) for folder in located.get("answers_awaited") or ()]
    collection = located.get("analyst_collection")
    ready = [
        p
        for p in awaited
        if (root in (p, p.parent) or (collection and root == Path(collection) == p.parent.parent))
        and (p / "answer.json").is_file()
    ]
    run: dict[str, Any] = {"operation": "ROAD_RUN", "road_id": str(located["road_id"])}
    ended = bool(located.get("ended"))
    if cro is not None and not ended:  # only a walking road can take a CRO folder
        run["road_inputs"] = {"cro_directory": str(Path(cro).resolve())}
        if ready:  # the road takes it before the answers that move its walk go in
            held = client.request(run, timeout=_flow_allowance(deadline, run))
            if held.get("status") == "REFUSED":
                return held
    for folder in ready:
        submit = {
            "operation": "AGENT_ANSWER_SUBMIT",
            "bundle_directory": str(folder),
            "agent_answer": _document(folder / "answer.json"),
        }
        answered = client.request(submit, timeout=_flow_allowance(deadline, submit))
        if answered.get("status") != "ACCEPTED":
            return answered
    if awaited and len(ready) == len(awaited):  # every answer it waits for went in just now
        run["road_checkpoint"] = int(located["checkpoint_seq"])
    ran = road_run(client, run, deadline, wake_thread=None if ended else thread)
    final = ran.get("checkpoint") or {}
    publication = final.get("publication") or {}
    subject, reviewed = publication.get("subject"), publication.get("review_publication_hash")
    if (
        ran.get("status") != "ENDED"
        or final.get("status") != "REVIEW_PUBLISHED"
        or not isinstance(subject, dict)
        or not subject
        or not reviewed
    ):
        return ran
    # The review the road published, read by the subject and review hash it recorded and
    # answered as the review's own continue answers it: its Evidence, its committee and, given
    # --package, its activation.
    read = {"operation": "EVIDENCE_CRO", **subject, "review_publication_hash": reviewed}
    evidence = chain.send("evidence", read)
    published = _review_published(chain, package, evidence, list(final.get("receipts") or []))
    return {**published, "road_id": ran.get("road_id")}


def _review_update_folders(workspace: Path, folders: list[Path]) -> tuple[Path, ...]:
    """Read the held bindings before filing and select one folder for each dated update."""
    representatives: dict[UUID, Path] = {}
    for folder in folders:
        try:
            binding = _bundle_binding(workspace, folder)
            if binding is None:
                raise FileNotFoundError("agent_bundle.not_prepared")
            book = binding.submission
            if book.keys().isdisjoint(
                {"update_task_id", "update_publication_hash", "position_basis"}
            ) and any(is_blake3(book.get(field)) for field in ("result_hash", "handoff_hash")):
                continue
            update = UUID(book["update_task_id"])
        except (KeyError, OSError, ValueError) as error:
            failure = LocalResearchClientError("local_client.document_unreadable")
            failure.document_location = {
                "file": str(folder),
                "expected": "a recorded binding for a dated update, result book, or handoff",
            }
            raise failure from error
        representatives.setdefault(update, folder)
    return tuple(representatives.values())


def review_continue(
    chain: _Chain,
    root: Path,
    *,
    package: str | None,
    cro_root: Path | None,
    answers: Mapping[Path, Mapping[str, Any]] | None = None,
    located: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The review's answers sent from their folders to their first correction or publication,
    then its offer followed: the CRO's bundle after the Analysts', the publication after the
    CRO's. The command finds the folders under `root` and reads each answer as it sends it;
    the Host's evidence-review road gives the exact answers it checked (`answers`)."""
    if (
        answers is None
        and (root / BUNDLE_WORKSPACE).is_file()
        and not (root / "answer.json").is_file()
    ):
        reads = chain.send(
            "analyst_reads", {"operation": "ANALYST_READS", "bundle_directory": str(root)}
        )
        if outcome_of(reads) != "OK":
            return chain.stop("analyst_reads", reads)
        if pending := reads.get("pending_analyst_reads"):
            return {
                "status": "ANALYST_READS",
                "remaining_bundles": pending["person_questions"][0]["analyst_reads_bundles"],
                "next_action": "ASK_THE_PERSON_ONCE",
                "detail": REVIEW_DETAIL["ASK_THE_PERSON_ONCE"],
                "steps": chain.steps,
                **pending,
            }
    folders = _answer_folders(root, package) if answers is None else list(answers)
    if answers is None:
        if folders == [root]:
            _authorize_bundle_answer(chain.client, root, chain.deadline, located=located)
        else:
            for folder in folders:
                if _review_folder_needs_proof(chain.client.workspace, folder):
                    held = chain.send("locate_review", _review_folder_request(folder))
                    _authorize_bundle_answer(chain.client, folder, chain.deadline, located=held)
            for folder in _review_update_folders(chain.client.workspace, folders):
                held = chain.send("locate_review", _review_folder_request(folder))
                if outcome_of(held) != "OK":
                    return held
    filed = file_answers(chain, folders, answers)
    if isinstance(filed, dict):
        return filed
    receipts, roles, book = filed
    evidence = chain.send("evidence", book)
    return review_read(
        chain,
        package,
        evidence,
        receipts,
        roles=roles,
        root=root,
        folders=folders,
        cro_root=cro_root,
    )


def answered_book(body: Mapping[str, Any]) -> dict[str, Any] | None:
    """The read of the book an answer's review is of, by the fact it states: while that review's
    publication runs, the answer offers no such read yet."""
    book = body.get("review_selector")
    return {"operation": "EVIDENCE_CRO", **book} if book else None


def file_answers(
    chain: _Chain, folders: list[Path], answers: Mapping[Path, Mapping[str, Any]] | None
) -> tuple[list[dict[str, Any]], set[str], dict[str, Any]] | dict[str, Any]:
    """Send each folder's answer, as it holds it or as `answers` gives it, and follow each
    accepted publication to its end: the receipts, the roles that answered and the request that
    reads the subject's Evidence; else the answer that stops it (corrections asked, a refusal)."""
    receipts: list[dict[str, Any]] = []
    corrections: list[dict[str, Any]] = []
    published: list[dict[str, Any]] = []
    roles: set[str] = set()
    book: dict[str, Any] | None = None
    followed = 0
    for folder in folders:
        answer = _document(folder / "answer.json") if answers is None else dict(answers[folder])
        submit = {
            "operation": "AGENT_ANSWER_SUBMIT",
            "bundle_directory": str(folder),
            "agent_answer": answer,
        }
        body = chain.send("submit", submit)
        # The Host's waiting places are full: the oldest accepted publication is followed to
        # free one, and the refused answer, never filed, is sent again.
        while body.get("failure_code") == "REFUSED_QUEUE_FULL" and followed < len(published):
            if (ended := chain.followed("publication", published[followed])) is not None:
                return ended
            followed += 1
            body = chain.send("submit", submit)
        if body.get("status") == "CORRECT":
            corrections.append(
                {
                    "bundle_directory": str(folder),
                    "agent_role": body.get("agent_role"),
                    "problems": body.get("problems"),
                    "rounds_left": body.get("rounds_left"),
                    "message": body.get("message"),
                }
            )
            continue
        if body.get("status") not in {"ACCEPTED", "DONE"}:
            return chain.stop("submit", body)
        roles.add(str(body.get("agent_role")))
        receipts.append({"bundle_directory": str(folder), **(body.get("receipt") or {})})
        published.append(body)
        book = book or answered_book(body)
    if corrections:
        return {
            "status": "REVIEW_ANSWERS_NEED_CORRECTION",
            "corrections": corrections,
            "receipts": receipts,
            "steps": chain.steps,
            "next_action": "CORRECT_THE_NAMED_ITEMS",
            "detail": (
                "Ask each named specialist to correct the named items in its own answer file, "
                "then run this command again; the accepted answers stand."
            ),
        }
    for body in published[followed:]:
        if (ended := chain.followed("publication", body)) is not None:
            return ended
    if book is None:
        return chain.stop("submit", published[-1])
    return receipts, roles, book


def review_read(
    chain: _Chain,
    package: str | None,
    evidence: dict[str, Any],
    receipts: list[dict[str, Any]],
    *,
    roles: set[str],
    root: Path,
    folders: list[Path],
    cro_root: Path | None,
) -> dict[str, Any]:
    """The review's offer followed once its answers are filed (`roles`, none when a date's
    positions left nothing to read): the CRO's bundle after the Analysts', the publication
    after the CRO's."""
    if roles == {"CRO"}:
        return _review_published(chain, package, evidence, receipts)
    remaining = len(analyst_bundle_requests(evidence))
    dossier_request = chain.offered(evidence, "dossier")
    if dossier_request is None:
        collection = root.parent if folders == [root] else root
        if (collection / BUNDLE_WORKSPACE).is_file():
            bundles = chain.bundles(evidence, collection)
            if isinstance(bundles, dict):
                return {**bundles, "remaining_bundles": remaining}
            if bundles:
                actions = analyst_bundle_actions(chain, bundles, collection)
                if "next_action" not in actions:
                    return {**actions, "remaining_bundles": remaining}
                return {
                    "status": "BOOK_REVIEW_READY",
                    "remaining_bundles": remaining,
                    "receipts": receipts,
                    "analyst_bundles": bundles,
                    "steps": chain.steps,
                    **actions,
                }
        return chain.stop("evidence", {**evidence, "remaining_bundles": remaining})
    dossier = chain.send("dossier", dossier_request)
    template = dossier.get("submission_template")
    if not template:
        return chain.stop("dossier", {**dossier, "remaining_bundles": remaining})
    if cro_root is None:
        raise LocalResearchClientError("local_client.cro_directory_required")
    written = _cro_bundle(chain, review_bundle_request("CRO", template), cro_root)
    if "answer_file" not in written:
        # A carried-forward review has nothing to answer; its own words say so.
        return chain.stop("cro_bundle", {**written, "remaining_bundles": remaining})
    return {
        "status": "CRO_BUNDLE_READY",
        "remaining_bundles": remaining,
        "receipts": receipts,
        "dossier": {
            key: dossier.get(key)
            for key in ("coverage_words", "review_state_words", "evidence_as_of")
            if key in dossier
        },
        "cro_bundle": written,
        "steps": chain.steps,
        "next_action": "DISPATCH_CRO",
        "detail": (
            "Start the CRO with its bundle: it submits its answer by its route. With its "
            "receipt back, `review continue --dir` on that folder publishes the review."
        ),
    }


_FIRST_USE: Final = {"title": "First use", "kind": "FIRST_USE"}
"""The first use's declaration, beside the sentence and named date."""

_FIRST_USE_ROAD: Final = (
    (
        "prepare",
        ("first-use", "prepare", "--sentence", "<sentence>", "--date", "<date>"),
        "Opens the first use for the named date and prepares its data; its data issues are "
        "yours to decide.",
    ),
    (
        "strategy",
        ("strategy", "build"),
        "Runs the strategy's required Alpha and Risk studies on their defaults and installs it.",
    ),
    (
        "book",
        ("strategy-book", "run", "--file", '{"strategy_package_id":"<package>"}', "--wait"),
        "Runs the package's whole-support book: the numerical check before it runs forward.",
    ),
    (
        "activate",
        ("strategy", "activate", "<book-task>"),
        "Activates the book (yours under the first use) and admits the date's update in the "
        "same act; wait for that update.",
    ),
    (
        "review",
        ("road", "run", "--road-id", "<review-road>"),
        "The Host started the review road on the date's update when activation admitted it "
        "(`next_requests.review`), and it prepares Evidence on the date's published positions "
        "in `--dir` once they publish: run it in the background to its next checkpoint and "
        "follow `checkpoint.next_action`. When it says `DISPATCH_ANALYSTS`, start one fresh "
        "Analyst per pack, with at most three active. For `READ_EACH_BUNDLE_HERE`, read each "
        "whole bundle in this session and submit its answer by its route.",
    ),
    (
        "cro",
        ("review", "continue", "--dir", "<dir>"),
        "Reads the Analysts' accepted answers and writes the CRO's bundle; start the CRO.",
    ),
    (
        "publish",
        ("review", "continue", "--dir", "<dir>-cro"),
        "Publishes the review of the date's positions.",
    ),
    (
        "committee",
        ("committee", "open", "--update", "<update-task>"),
        "Opens the committee on the date's positions: prepare the bundles it offers, start "
        "Alpha, Risk and the CRO, submit your stance, wait as the PM and rule; the verdict "
        "closes it.",
    ),
    (
        "report",
        (
            "request",
            "--from",
            "<workspace>/output/<session>/committee/floor.json",
            "--action",
            "report",
        ),
        "Exports the report from the closed floor (`committee show --output`): the date's "
        "positions, their review and the committee's record.",
    ),
)
"""The first use on the large list in order: each step's command and what it leaves the agent."""
_NASDAQ_100_ROAD: Final = (
    _FIRST_USE_ROAD[0],
    (
        "start",
        ("strategy", "deploy", "strongest-twenty"),
        "Starts the example, one short file the person can open, ask about and change (yours "
        "under the first use): it begins from cash, and the same act makes the date's positions "
        "and starts their review.",
    ),
    *(step for step in _FIRST_USE_ROAD if step[0] in {"review", "cro", "publish"}),
    *_FIRST_USE_ROAD[-2:],
)
"""The first use on the Nasdaq-100: the example's start in place of a build, a book and its
activation."""

_CODEX_FIRST_USE_ROLES: Final = {
    "review": ("alphalattice_evidence_analyst",),
    "cro": ("alphalattice_cro",),
}


_NOT_RECORDED: Final = (
    "This workspace was prepared before, so its first use came then: this sentence is not "
    "recorded as a goal, and no step is delegated under it."
)
"""What a first use of a prepared workspace says of its sentence."""


def _held_first_use_analyst(
    answer: dict[str, Any], first_use: dict[str, Any], question: Mapping[str, Any]
) -> None:
    """Present the opening's one `question`, still unanswered, in place of the review's own on
    who reads, which its yes answers: on Overview while the Workbench is open, else by relay."""
    offered = answer.get("person_questions") or ()
    on_home = any(isinstance(q, dict) and q.get("on_the_page") for q in offered)
    for part in (answer, answer.get("checkpoint") or {}):
        for key in ("ask_now", "person_questions", "next_action", "detail"):
            part.pop(key, None)
        requests = part.get("next_requests") or {}
        if (requests.get("relay") or {}).get("operation") == "ANALYST_READS_SET":
            part["next_requests"] = {
                key: request for key, request in requests.items() if key != "relay"
            }
    answer["next_action"] = "RELAY_FIRST_USE_ANSWERS"
    if on_home and question.get("question_id"):
        shown = ("code", "question_id", "words", "words_zh")
        answer["person_questions"] = [{**{k: question[k] for k in shown}, "on_the_page": True}]
        answer["detail"] = (
            "The review is waiting for this first use's one question, which the open Workbench "
            "shows on Overview, under Yours to decide. Say so in one sentence, do not ask it "
            "here, run the offered wait, and at the person's answer run the offered command."
        )
        return
    if kept := first_use.pop("if_answered_here", None):  # the Workbench closed since
        first_use["ask_now"] = [ask for ask in kept if ask["kind"] == question["code"]]
    answer["detail"] = (
        "The review is waiting for the one question in first_use.ask_now. "
        "Use the opening's relay for the person's answer, then run the offered command."
    )


_INPUT_SUPPORT_STOPS: Final = frozenset(
    {
        "model_training.complete_model_history_unavailable",
        "portfolio_research.benchmark_support_absent",
        "research_experiment.insufficient_listing_support",
    }
)
"""A strategy build's refusals on its prepared input's own support, which no step of the road
widens: a first use whose build stops on one stands at its prepared data."""


_FIRST_USE_ELSEWHERE: Final = frozenset(
    {
        "goal.first_use_already_opened",
        "local_client.first_use_completed",
        "local_client.first_use_unfinished",
    }
)
"""Goal openings answered with the project's own first use: that answer is the whole way on."""


def _say_opening(flow: str, asks: Sequence[Mapping[str, Any]], sentence: str) -> None:
    """Say the opening's question on a line of its own, for a session that reads the command as it
    runs: its words in the person's language."""
    _path, words = answer_heads.asked({"first_use": {"ask_now": list(asks)}}, language_of(sentence))
    if words:
        _write_progress({"flow": flow, "step": "ask_now", "ask_now": words})


def _first_use_steps(client: LocalResearchClient, args: argparse.Namespace) -> dict[str, Any]:
    """Run first use."""
    from alphalattice.interface.local_application.goals import (  # lazy: first-use orchestration
        FIRST_USE_ASK_FIRST,
        FIRST_USE_ON_HOME_NOW,
        NASDAQ_100,
        first_use_ask,
        first_use_asks,
        launched,
        target_sessions,
    )
    from alphalattice.protocols.actor_execution.bundles import (  # lazy: first-use roles
        COMMITTEE_MEMBER_AGENTS,
    )

    chain = _chain(client, args, "first_use")
    try:
        named = target_sessions(date.fromisoformat(str(args.target_date)))
    except ValueError as error:
        code = "local_client." + (
            "first_use_date_outside_calendar"
            if str(error) == "first_use.date_outside_calendar"
            else "first_use_date_invalid"
        )
        refusal = client_refusal(code)
        return {
            "status": "REFUSED",
            "failure_code": code,
            "detail": refusal.detail,
            "next_action": refusal.next_action,
            chain.name: {"steps": chain.steps},
        }
    from alphalattice.interface.local_application.native_bridge import (  # lazy: first use
        first_use_setup,
    )
    from alphalattice.interface.local_application.plain_agents import (  # lazy: first use
        session_tool,
    )
    from alphalattice.interface.local_application.task_folder import (  # lazy: first use
        goes_with_its_task,
    )

    setup, refused = first_use_setup(client.workspace, args.agent_setup)  # setup first
    if refused:
        return {**refused, chain.name: {"steps": chain.steps}}
    asks: dict[str, Any] = {}
    session = agent_session(cli_invocation.environment())
    app = agent_app(session[0] if session is not None else TERMINAL_SETUP_APP)
    vendor = app.host_id
    roles = (
        {**_CODEX_FIRST_USE_ROLES, "committee": tuple(COMMITTEE_MEMBER_AGENTS.values())}
        if app.behavior.helper_sessions and session is not None
        else {}
    )
    tool = session_tool(session)
    plain = tool is not None and not all(tool.lists(r) for step in roles.values() for r in step)

    def opening_asks(prefix: tuple[str, ...], starts_on: object = None) -> dict[str, Any]:
        offered = first_use_asks(
            prefix,
            _NASDAQ_100_ROAD if starts_on == NASDAQ_100 else _FIRST_USE_ROAD,
            chain.person_questions,
            roles=roles,
            vendor=vendor,
            plain=plain,
            folder=goes_with_its_task(client.workspace),
        )
        offered["ask_now"] = [{"relay": item["relay"], **item} for item in offered["ask_now"]]
        return offered

    def read_opening(opened: dict[str, Any]) -> None:
        """Carry the Host's binding notice and expose an opened Goal's network question."""
        if setup.get("status") == "BIND_ON_FIRST_RESEARCH_REQUEST" and isinstance(
            notice := opened.get("session_binding"), dict
        ):
            setup.update(notice, session_binding=notice)
        if not opened.get("goal_id"):
            return
        asks.update(opening_asks(_entry_of(client), opened.get("first_use_list")))
        if kept := opened.get("list_kept"):
            asks["list_kept"] = kept
        # Another app's shell shows a command's output only at its end, where the answer asks.
        if app.behavior.streams_shell_output:
            _say_opening(chain.name, asks["ask_now"], str(args.objective))

    def continue_at_cap(answer: dict[str, Any]) -> dict[str, Any]:
        if not _at_wait_cap(answer) or outcome_of(answer) != "PENDING":
            return answer
        package = (answer.get(chain.name) or {}).get("strategy_package_id")
        if chain.ended_to_ask:
            answer["detail"] = first_use_ask(FIRST_USE_ON_HOME_NOW, vendor)
            if asks["ask_now"]:  # one step at a time: an agent told to do both did one of them
                answer |= {
                    "next_action": "ASK_THE_PERSON_THEN_RUN_THE_CONTINUATION",
                    "detail": first_use_ask(FIRST_USE_ASK_FIRST, vendor),
                }
        answer["first_use"]["continuation"] = _first_use_resume(
            chain.client, args, package=package, save_answer=True
        )
        return answer

    # Codex reads a command's output as it runs: its wait goes on beside the question.
    asks_at_once = not app.behavior.streams_shell_output and chain.wake is None
    answer, note = _prepared(
        chain, str(args.objective), named, args, read_opening, asks_at_once=asks_at_once
    )
    if answer.get("failure_code") in _FIRST_USE_ELSEWHERE:
        return answer
    prefix = _entry_of(client)
    if not asks:
        asks = opening_asks(prefix)
    road = asks["road"]

    answer[chain.name] = {
        "ask_now": asks["ask_now"],
        **answer.get(chain.name, {"steps": chain.steps}),
        "date": named,
        "setup": setup,
        **asks,
        **({"sentence": note} if note else {}),
    }
    if answer.get("status") == "ALREADY_PREPARED":
        intents = chain.send("workspace", {"operation": "WORKSPACE_SHOW"}).get("intents") or ()
        forwards = [i for i in intents if i.get("flow") == "RUN_FORWARD"]
        root = getattr(args, "bundle_root", None)
        package = getattr(args, "strategy_package_id", None)  # the road's own, across a wake
        chosen = [i for i in forwards if package in (None, i.get("strategy_package_id"))]
        if package is None and len(chosen) > 1:  # a rerun's road: the one package past its book
            chosen = [i for i in chosen if i.get("status") != "NO_BOOK_YET"]
        # The goal delegates the road: it goes on to the review the Host starts on the date's
        # update, its bundles in the folder named, else the first use's own, from a finished book
        # never activated too; once that book was activated, the one intent it would take stops
        # at the book's controls.
        road_on = note is None and len(chosen) == 1
        forward: dict[str, Any] = chosen[0] if road_on else (forwards or [{}])[0]
        package = forward.get("strategy_package_id")
        booked = bool(package) and forward.get("status") != "NO_BOOK_YET"
        activated = booked and forward.get("status") != "BOOK_NOT_ACTIVATED"
        file_runs = forward.get("status") == "FILE_RUNS"  # its rerun joins its road by its folder
        if root is None and road_on and (file_runs or not activated):
            root = client.workspace / FIRST_USE_REVIEW
            args = argparse.Namespace(**{**vars(args), "bundle_root": root})
            if chain.wake is not None:  # a Codex wake's rerun names that folder too
                chain.wake = (chain.wake[0], _rerun(prefix, args))
        if root is not None and road_on:
            others = [
                str(i["strategy_package_id"])
                for i in forwards
                if i is not chosen[0] and i.get("strategy_package_id")
            ]
            ended = _forward(chain, args, chosen[0], Path(root).resolve(), others)
            code = str((ended or {}).get("failure_code") or "").split(":", 1)[0]
            if (
                ended is not None
                and outcome_of(ended) == "REFUSED"
                and code in _INPUT_SUPPORT_STOPS
                and not (ended.get(chain.name) or {}).get("strategy_package_id")
            ):
                # Its build stopped on the input's support: the first use stands at its prepared
                # data, naming that stop, whose own offers are its next steps.
                stop = {key: ended[key] for key in ("failure_code", "detail") if ended.get(key)}
                answer[chain.name] |= {
                    **(ended.get(chain.name) or {}),
                    "stopped_at": "strategy",
                    "stop": stop,
                }
                offered = ("next_action", "next_requests")
                return {**answer, **{key: ended[key] for key in offered if key in ended}}
            elif ended is not None:
                prepared = {  # the prepared data's own version and left-out companies stay read
                    key: answer[key]
                    for key in ("published_binding_hash", "left_out")
                    if answer.get(key) is not None and ended.get(key) is None
                }
                answer = {
                    **ended,
                    **prepared,
                    chain.name: {**answer[chain.name], **ended.get(chain.name, {})},
                }
                opening = {q["code"]: q for q in chain.person_questions}
                if (
                    ended.get("status") == "PERSON_DECISION"
                    and "network.daily_updates" in opening
                    and (offered_requests(ended).get("relay") or {}).get("operation")
                    == "ANALYST_READS_SET"
                ):
                    _held_first_use_analyst(
                        answer, answer[chain.name], opening["network.daily_updates"]
                    )
                    if (run := answer["next_requests"].get("run")) is not None:
                        answer["next_command"] = command(run, prefix=tuple(prefix))
                stood = (answer[chain.name].get("strategy_package_id"), ended.get("activation"))
                _past_a_short_book(answer, *stood, forwards, prefix, args)
                launched(answer, vendor)
                return continue_at_cap(answer)
        if file_runs:
            words = [*prefix, "research-update", "show", "--package", str(package)]
            answer["next_commands"] = {"latest_update": join(words, shell())}
        elif booked:
            words = [*prefix, "strategy-book", "controls", "--package", str(package)]
            answer["next_commands"] = {"books": join(words, shell())}
            _past_a_short_book(answer, package, forward.get("activation"), forwards, prefix, args)
        elif package and note is None:  # the road, on the package whose book comes next
            taken = argparse.Namespace(**{**vars(args), "strategy_package_id": package})
            answer["next_command"] = _rerun(prefix, taken)
        else:
            answer["next_command"] = road[2 if package else 1]["command"].replace(
                "<package>", str(package)
            )
    launched(answer, vendor)
    return continue_at_cap(answer)


def _past_a_short_book(
    answer: dict[str, Any],
    package: object,
    activation: dict[str, Any] | None,
    forwards: list[dict[str, Any]],
    prefix: tuple[str, ...],
    args: argparse.Namespace,
) -> None:
    """Where `package`'s book is too short to run forward, say so in the first use's own answer,
    with the first use of the next installed package whose book is not held, or that none is
    left."""
    held = (activation or {}).get("held") or {}
    code = str(held.get("failure_code") or "").partition(":")[0]
    if code != "strategy_activation.book_shorter_than_its_activation":
        return
    short = worded(held.get("detail"))
    stopped = [i for i in forwards if (i.get("activation") or {}).get("held")]
    past = {package, *(i.get("strategy_package_id") for i in stopped)}
    others = (answer.get("first_use") or {}).get("other_packages") or []
    listed = [i.get("strategy_package_id") for i in (*forwards, *others)]
    onward = next((p for p in listed if p and p not in past), None)
    if onward is None:
        answer["detail"] = f"{short} {worded('local_client.first_use_no_package_left')}"
        return
    said = str(worded("local_client.first_use_next_package")).format(package=onward)
    answer["detail"] = f"{short} {said}"
    taken = argparse.Namespace(**{**vars(args), "strategy_package_id": onward})
    answer["next_command"] = _rerun(prefix, taken)


def _prepared(
    chain: _Chain,
    sentence: str,
    named: dict[str, object],
    args: argparse.Namespace,
    read_opening: Callable[[dict[str, Any]], None],
    *,
    asks_at_once: bool = False,
) -> tuple[dict[str, Any], str | None]:
    """Read the Goal's opening reply, then prepare data or return the first stop; with
    ``asks_at_once``, the first call past the preparation's admission ends there while the
    opening's questions stand unanswered."""
    from alphalattice.interface.local_application.goals import (  # lazy: first use
        NEW_RESEARCH_SCOPE,
        delegated_network,
    )

    criterion = (
        f"The positions for {named['entry_session']}, with their review, stand for the person."
    )
    named_list = getattr(args, "first_use_list", None)
    declaration = {
        **_FIRST_USE,
        "objective": sentence,
        "target_date": named["named_date"],
        "criteria": [{"criterion_id": "positions", "text": criterion}],
        **({"scope": NEW_RESEARCH_SCOPE} if getattr(args, "new_research", 0) else {}),
        **({"first_use_list": named_list} if named_list is not None else {}),
    }
    opened = chain.send("goal", {"operation": "GOAL_OPEN", "goal_declaration": declaration})
    chain.person_questions = opened.get("person_questions", [])
    goal_id = opened.get("goal_id")
    if goal_id:
        chain.client.goal = str(goal_id)
    read_opening(opened)
    if review := opened.get("first_use_review"):  # resumed past its activation: join its review
        args.bundle_root = getattr(args, "bundle_root", None) or review["bundle_directory"]
        args.strategy_package_id = review["strategy_package_id"]
    note = None
    if not goal_id:
        if opened.get("failure_code") != "goal.first_use_after_preparation":
            return chain.stop("goal", opened), None
        note = _NOT_RECORDED
    issues = chain.send("issues", {"operation": "DATA_ISSUES"})
    resumes = [
        request
        for name, request in (issues.get("next_requests") or {}).items()
        if name.startswith("continue:")
        and request.get("operation") in {"WORKSPACE_PREPARE_CONFIRM", "WORKSPACE_PREPARE_PLAN"}
    ]
    # One admitted owner continuation, once every case is decided; never choose among Tasks.
    if resumes and (
        len(resumes) != 1
        or any(
            issue["status"] != "CONFIRMED_PENDING_REVALIDATION"
            for issue in issues.get("issues", ())
        )
    ):
        return chain.stop("issues", issues), note
    resume = resumes[0] if resumes else {"operation": "WORKSPACE_PREPARE_PLAN"}
    if resume["operation"] == "WORKSPACE_PREPARE_CONFIRM":
        started = chain.send("confirm", resume)
    else:
        plan = chain.send("plan", resume)
        if chain.offered(plan, "producer") is not None:
            if (ended := chain.followed("preparation_source", plan)) is not None:
                return ended, note
            plan = chain.send("plan", resume)
            if chain.offered(plan, "producer") is not None:
                return chain.stop("plan", plan), note
        if (network := delegated_network(plan, chain.client.goal)) is not None:
            # The plan's network opening is the goal's own delegation: the flow sends it and
            # plans again, so the agent runs no step of its own between them.
            opened = chain.send("network", network)
            if outcome_of(opened) != "OK":
                return chain.stop("network", opened), note
            plan = chain.send("plan", resume)
        if plan.get("status") == "ALREADY_PREPARED":
            asked = _asked(chain, declaration, plan) if asks_at_once else None
            return asked or plan, note
        confirm = chain.offered(plan, "confirm")
        if confirm is None and outcome_of(plan) != "PENDING":
            return chain.stop("plan", plan), note
        started = plan if confirm is None else chain.send("confirm", confirm)
    if asks_at_once and (asked := _asked(chain, declaration, started)) is not None:
        return asked, note
    retried_at = None
    while (ended := chain.followed("preparation", started)) is not None:
        if "data.truth_review_required" in {
            ended.get("failure_code"),
            ended.get("latest_failure_code"),
        }:
            return chain.stop("issues", chain.send("issues", {"operation": "DATA_ISSUES"})), note
        retry = ended.get("retry_after_at")
        offered = chain.offered(ended, "resume")
        if (
            ended.get("next_action") != "WAIT_FOR_PROVIDER_THEN_RESUME_PREPARATION"
            or not isinstance(retry, str)
            or retry == retried_at
            or offered is None
            or offered.get("operation") != "WORKSPACE_PREPARE_CONFIRM"
            or not _wait_for_preparation_retry(chain, datetime.fromisoformat(retry))
        ):
            return ended, note
        retried_at = retry
        started = chain.send("confirm", offered)
    prepared = chain.send("prepared", {"operation": "WORKSPACE_PREPARE_PLAN"})
    if prepared.get("status") != "ALREADY_PREPARED":
        return chain.stop("prepared", prepared), note
    return prepared, note


def _asked(
    chain: _Chain, declaration: dict[str, Any], admitted: dict[str, Any]
) -> dict[str, Any] | None:
    """The answer that ends a first use's wait so its opening questions are asked now: the
    preparation read once as it stands, running, ended or stopped. None where none stands
    unanswered, or an earlier call handed them over, which the Host records with its answer."""
    if not chain.person_questions:
        return None
    stopped = chain.followed("preparation", admitted, at_once=True)
    request = {"operation": "GOAL_OPEN", "goal_declaration": declaration, "opening_asks": True}
    if not chain.send("asked", request).get("opening_asks"):
        return None
    if stopped is not None and not _at_wait_cap(stopped):
        return stopped  # its own way on, the questions beside it
    chain.ended_to_ask = True
    stands = stopped or chain.followed_answer or admitted
    capped = {**stands, **_STILL_RUNNING, "wait_status": "MAX_WAIT_REACHED"}
    return chain.stop("preparation", capped)


def _wait_for_preparation_retry(chain: _Chain, retry: datetime) -> bool:
    """Wait once for the time the provider's deferral names, if the road can reach it."""
    delay = (retry - utc_now()).total_seconds()
    if delay >= chain.deadline - time.monotonic():
        return False
    if delay > 0:
        _sleep_before_read(delay, chain.deadline)
    return time.monotonic() < chain.deadline


def _forward(
    chain: _Chain,
    args: argparse.Namespace,
    forward: dict[str, Any],
    root: Path,
    others: list[str],
) -> dict[str, Any] | None:
    """The first use's road past its preparation, under its goal's delegation, from where the
    workspace stands (`forward`, its one RUN_FORWARD intent): the strategy built on its
    defaults, its book run, activated as the goal carries the person's yes, the date's first
    update followed to its end, then the review road the Host started on that update in `root`
    (`--dir`), joined to its next checkpoint.

    Each step is the request the agent sends by hand, under the same caller; the first stop or
    the review's person question is the answer. An installation serving several packages goes
    on with the first use's book it names (else the first it lists) and names it from then on
    (`--package` in a Codex wake's rerun, beside `--update`), so a rerun resumes the same package;
    the answer names the others (`others`, or the build's) with their book requests, to offer the
    person once the first use is done. A rerun past an activation its wait outlived joins the
    review road the Host approved there. None where the road holds nothing this call takes: a
    strategy already running forward with no update named and no such road.

    On the Nasdaq-100 there is nothing to build or run first: the example is started, from cash.
    """
    if (start := offered_requests(forward).get("start")) is not None:
        return _example_started(chain, args, start, root)
    package = forward.get("strategy_package_id")
    status = forward.get("status") or (forward.get("activation") or {}).get("status")
    installed: dict[str, Any] = {}
    if package is None:
        built = _built(chain, [])
        packages = [str(p) for p in built.get("strategy_package_ids") or []]
        if built.get("status") != "STRATEGY_INSTALLED" or not packages:
            return built  # the build's own stop
        (package, others), status = _first_use(built), "NO_BOOK_YET"
        installed = {"strategy_package_ids": packages}  # as the build's own answer names them
    if getattr(args, "strategy_package_id", None) != package:
        args = argparse.Namespace(**{**vars(args), "strategy_package_id": package})
        if chain.wake is not None:  # a Codex wake's rerun goes on with this package
            chain.wake = (chain.wake[0], _rerun(_entry_of(chain.client), args))
    later = [_later(p, {}) for p in others]
    ended = _booked(chain, args, package, status, root)
    if ended is None:
        return None
    named = {"strategy_package_id": package, **installed}  # the package its road goes on with
    named |= {"other_packages": later} if later else {}
    return {**ended, chain.name: {**(ended.get(chain.name) or {}), **named}}


def _example_started(
    chain: _Chain, args: argparse.Namespace, start: dict[str, Any], root: Path
) -> dict[str, Any]:
    """The example's `start` sent under the goal's delegation with the review's folder named, and
    the road from its first positions."""
    _bundle_output(root, {})  # a folder the review cannot take is refused before the start
    sent = chain.send("start", {**start, "bundle_directory": str(root)})
    started, stopped = _start_answered(chain, "start", sent)
    if stopped or (package := started.get("strategy_package_id")) is None:
        return started if stopped else chain.stop("start", started)
    ended = _from_first_update(chain, args, str(package), "start", started, root)
    named = {"strategy_package_id": package}
    return {**ended, chain.name: {**(ended.get(chain.name) or {}), **named}}


def _start_answered(chain: _Chain, step: str, sent: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """A strategy's start as its Task answers it, and whether the road stops there."""
    if outcome_of(sent) != "PENDING":
        return sent, False
    if (ended := chain.followed(step, sent)) is not None:
        return ended, True
    assert chain.followed_answer is not None
    return chain.followed_answer["activation_result"], False


def _activated_review(
    chain: _Chain, package: str, root: Path, book: object
) -> dict[str, Any] | None:
    """The review road the Host approved at `package`'s activation on its book in `root`, still
    unended, joined to its next checkpoint, as the activation's own answer joins it; None where
    there is none (the network not allowed, or the review ended)."""
    if not book:
        return None
    review = first_use_review(package, str(root), book=str(book))
    locate = {**review, "operation": "ROAD_PROPOSE"}  # a read: it approves nothing
    located = chain.send("locate_review", locate)
    if outcome_of(located) != "OK" or not located.get("road_id"):
        return None
    joined = {"operation": "ROAD_RUN", "road_id": str(located["road_id"])}
    return road_run(
        chain.client, joined, chain.deadline, wake_thread=_thread(chain), flow=chain.name
    )


def _located_review(chain: _Chain, root: Path, key: str, subject: str) -> dict[str, Any] | None:
    """The review road the Host started in the folder `root` on this subject (the input `key`),
    joined to its next checkpoint; None where that folder holds no road of it."""
    locate = {"operation": "ROAD_PROPOSE", "road": _EVIDENCE_ROAD, "bundle_directory": str(root)}
    located = chain.send("locate_review", locate)
    named = (located.get("road_inputs") or {}).get(key)
    if outcome_of(located) != "OK" or not located.get("road_id") or named != subject:
        return None
    joined = {"operation": "ROAD_RUN", "road_id": str(located["road_id"])}
    return road_run(
        chain.client, joined, chain.deadline, wake_thread=_thread(chain), flow=chain.name
    )


def _thread(chain: _Chain) -> str | None:
    """The Codex thread a road's wake goes to, while the chain still holds its wake."""
    return None if chain.wake is None else chain.wake[0]


def _booked(
    chain: _Chain, args: argparse.Namespace, package: str, status: object, root: Path
) -> dict[str, Any] | None:
    """The road from `package`'s book: run when it has none yet, activated under the goal's
    delegation with the review's folder named, then the review road the Host started on the
    activated book, joined at once, so its first briefs reach the lead while the date's update
    runs or is held. Where the Host started none, the date's update is followed to its end and
    the agent's own review road runs on it. Both prepare in `root`."""
    reference = {"update_task_id": getattr(args, "update_task_id", None)}
    whole_references(reference, chain.client.workspace)
    update = reference["update_task_id"]
    # A rerun: the Host's road on this update, by its folder, else its own.
    if update is not None and (joined := _located_review(chain, root, "update_task_id", update)):
        return joined
    if update is None and status == "FILE_RUNS":  # a rerun: it has no book, its road's folder
        return _located_review(chain, root, "strategy_package_id", package)
    if update is None:
        if status == "NO_BOOK_YET":
            _bundle_output(root, {})  # a folder the review cannot take is refused before the book
            book = {"operation": "RUN", "spec": {"strategy_package_id": package}}
            if (ended := chain.followed("book", chain.send("book", book))) is not None:
                return ended
        controls = chain.send(
            "activation", {"operation": "CONTROLS", "strategy_package_id": package}
        )
        activation = controls.get("activation") or {}
        if activation.get("status") == "ACTIVE":  # a rerun past an activation its wait outlived:
            # its road may have written its briefs in the folder already
            return _activated_review(chain, package, root, activation.get("book_task_id"))
        if status != "NO_BOOK_YET":
            _bundle_output(root, {})  # a folder the review cannot take is refused before activation
        activate = chain.offered(activation, "activate")
        if activate is None:
            return chain.stop("activation", controls)
        activated = chain.send(
            "activate",
            {**activate, "operation": "STRATEGY_ACTIVATE_RUN", "bundle_directory": str(root)},
        )
        activated, stopped = _start_answered(chain, "activate", activated)
        return (
            activated
            if stopped
            else _from_first_update(chain, args, package, "activate", activated, root)
        )
    run = chain.send("update", {"operation": "STATUS", "task_id": update})
    return _own_review(chain, package, update, run, root)


def _from_first_update(
    chain: _Chain,
    args: argparse.Namespace,
    package: str,
    step: str,
    started: dict[str, Any],
    root: Path,
) -> dict[str, Any]:
    """The road on from a strategy's start (`step`, and its answer): the review road the Host
    started, joined at once, else the date's update followed to the agent's own review of it."""
    run = (started.get("update") or {}).get("run") or {}
    if run.get("task_id"):  # the date's update the start admitted, named for its reader
        task_id = str(run["task_id"])
        dated = {"step": "dated_update", "sent": "STRATEGY_ACTIVATE_RUN", "outcome": "OK"}
        chain.steps.append(dated | {"task_id": task_id})
        chain.progress("dated_update", "STRATEGY_ACTIVATE_RUN", task_id, outcome="OK")
    if outcome_of(started) != "REFUSED" and (
        review := chain.offered(started, "review")
    ):  # the Host's road, on an activated book: its briefs come before the update ends
        return road_run(
            chain.client, review, chain.deadline, wake_thread=_thread(chain), flow=chain.name
        )
    if outcome_of(started) == "REFUSED" or not run.get("task_id"):
        return chain.stop(step, started)  # refused, or its date's update held
    update = str(run["task_id"])
    if chain.wake is not None:  # a Codex wake's rerun goes on from this update
        named = argparse.Namespace(**{**vars(args), "update_task_id": update})
        chain.wake = (chain.wake[0], _rerun(_entry_of(chain.client), named))
    return _own_review(chain, package, update, run, root)


def _own_review(
    chain: _Chain, package: str, update: str, run: dict[str, Any], root: Path
) -> dict[str, Any]:
    """The agent's own review of the date's `update`, once that has ended: the Host started no
    road."""
    chain.followed_answer = None
    if (ended := chain.followed("update", run)) is not None:
        return ended
    document = first_use_review(package, str(root), update=update)
    return road_run(
        chain.client, document, chain.deadline, wake_thread=_thread(chain), flow=chain.name
    )


_ROUNDS: Final = 4
"""The strategy controls read at most this often: training, the Alpha studies, the Risk study
once its window is known, and the plan. Within the Alpha studies' round they are read again
after each study, so the Risk study starts once a calibrated study names its window."""


def _build_steps(client: LocalResearchClient, args: argparse.Namespace) -> dict[str, Any]:
    """`strategy build`: the strategy's required studies on their defaults, then the strategy
    prepared and installed from them, in one call.

    Each round reads the controls and takes every step offered, each to its end: missing
    training inputs, each component's Alpha study, then the Risk study once a calibrated study
    names its window; then plan, preparation and installation. The Risk study starts as soon as
    its window is named and runs beside the next Alpha study and the preparation that uses its
    sealed returns, as the Host admits. Finished steps are reused. A stop during the studies
    includes their outcomes once the studies running beside it end. An agent choosing a model,
    a window or a parent sends the steps itself.
    """
    chain = _chain(client, args, "strategy_build")
    carried = _carried(chain, getattr(args, "study_task_ids", None) or [])
    studies: list[dict[str, Any]] = []
    answer = _built(chain, studies)
    if not _waking(answer):  # a wake's rerun answers, and reads its studies then
        started = {study["task_id"] for study in studies}
        studies += [study for study in carried if study["task_id"] not in started]
        if unread := _read_outcomes(chain, studies):  # the result stands; the reads wait
            held = answer.setdefault("next_requests", {})
            held.update({f"outcome:{t}": {"operation": "STATUS", "task_id": t} for t in unread})
            answer.get(chain.name, answer)["outcomes_unread"] = unread
    studies.sort(key=_study_order)  # in the order they ran: Risk's beside the next component's
    if chain.name in answer:
        answer[chain.name]["studies"] = studies
    return answer


def _carried(chain: _Chain, tasks: list[str]) -> list[dict[str, Any]]:
    """The studies a wake's rerun carries (`--study`), which the build started before the wake,
    each described by its own study's readback; a Task that is not a research experiment of this
    workspace refuses the build."""
    carried = []
    references = [{"task_id": task} for task in tasks]
    whole_references(references, chain.client.workspace)
    for task in dict.fromkeys(reference["task_id"] for reference in references):
        read = chain.send("carried_study", {"operation": "STATUS", "task_id": task})
        if read.get("task_kind") != "research_experiment":
            raise LocalResearchClientError("local_client.request_invalid")
        study = chain.send(
            "carried_readback", {"operation": "EXPERIMENT_READBACK", "task_id": task}
        )
        document = study.get("document") or {}  # a study that has not ended reads none
        experiment = document.get("experiment") or {}
        carried.append(
            {
                "kind": experiment.get("kind"),
                "component_id": (document.get("alpha") or {}).get("component_recipe_id"),
                "sessions": experiment.get("sessions"),
                "model_lifecycle": study.get("model_lifecycle"),
                "task_id": task,
            }
        )
    return carried


def _built(chain: _Chain, studies: list[dict[str, Any]]) -> dict[str, Any]:
    """The rounds, the plan, the preparation and the installation; `studies` records each study
    as it starts."""
    controls: dict[str, Any] = {}
    for _round in range(_ROUNDS):
        controls = chain.send("controls", {"operation": "RESEARCH_STRATEGY_CONTROLS"})
        routes = _routes(controls)
        if not routes:
            break
        beside: list[dict[str, Any]] = []  # the Risk study while the other inputs come ready
        while routes:
            name, route = routes.pop(0)
            started = _started(chain, route, studies, controls.get("risk_windows") or [])
            if chain.name in started:
                return _after(chain, beside, started, studies) or started
            if name == "risk" and outcome_of(started) == "PENDING":
                beside.append(started)
                continue
            if (ended := _followed(chain, started, studies)) is not None:
                return _after(chain, beside, ended, studies) or ended
            if routes and not beside and all(name != "risk" for name, _ in routes):
                controls = chain.send("controls", {"operation": "RESEARCH_STRATEGY_CONTROLS"})
                routes = [route for route in _routes(controls) if route[0] == "risk"] + routes
        if beside:
            controls = chain.send("controls", {"operation": "RESEARCH_STRATEGY_CONTROLS"})
            if _declared_strategy_plan(chain, controls):
                break
            if (
                ended := chain.followed("task", beside[0], until_offer="strategy_controls")
            ) is not None:
                return ended
            follow = chain.followed_answer or {}
            if chain.offered(follow, "strategy_controls"):
                controls = chain.send("controls", {"operation": "RESEARCH_STRATEGY_CONTROLS"})
                if _declared_strategy_plan(chain, controls):
                    break
                if (ended := _after(chain, [follow], None, studies)) is not None:
                    return ended
    else:
        return chain.stop("controls", controls)
    plan_request = chain.offered(controls, "plan")
    if plan_request is None:
        return chain.stop("controls", controls)
    plan = chain.send("strategy_plan", plan_request)
    prepare = chain.offered(plan, "prepare")
    if prepare is None:
        return chain.stop("strategy_plan", plan)
    prepared = chain.send("strategy", prepare)
    if (ended := chain.followed("strategy", prepared)) is not None:
        return ended
    # A finished preparation answers as its readback. One followed to its end, new or met still
    # running, answered before that end, so it is read now.
    readback = prepared
    if chain.offered(prepared, "install_non_default") is None and outcome_of(prepared) == "PENDING":
        read = {"operation": "RESEARCH_STRATEGY_READBACK", "task_id": prepared["task_id"]}
        readback = chain.send("strategy_readback", read)
    install = chain.offered(readback, "install_non_default")
    if install is None:
        return chain.stop("strategy_readback", readback)
    installed = chain.send("install", install)
    packages = installed.get("strategy_package_ids") or []
    if outcome_of(installed) != "OK" or not packages:
        return chain.stop("install", installed)
    # The installation may serve several packages. The book offered, the numerical check before
    # a package runs forward, is the first use's, the package its road goes on with (`_forward`);
    # the others are named with their book requests, for the person once the first use is done,
    # so no check runs for a package nobody activates.
    first, others = _first_use(installed)
    offered = installed.get("next_requests") or {}
    return {
        "status": "STRATEGY_INSTALLED",
        "strategy_package_ids": packages,
        "authority_hash": installed.get("authority_hash"),
        **{
            field: installed[field]
            for field in ("book_weight_rules", "detail", "first_use_strategy_package_id")
            if field in installed
        },
        "studies": studies,
        "steps": chain.steps,
        "next_requests": {
            **{name: v for name, v in offered.items() if name.partition(":")[2] not in others},
            f"book:{first}": {"operation": "RUN", "spec": {"strategy_package_id": first}},
        },
        **({"other_packages": [_later(p, offered) for p in others]} if others else {}),
    }


def _first_use(installed: dict[str, Any]) -> tuple[str, list[str]]:
    """The package a first use goes on with, as the installation names it (else the first it
    lists), and the others in the installation's order."""
    packages = [str(p) for p in installed.get("strategy_package_ids") or []]
    named = installed.get("first_use_strategy_package_id")
    first = named if named in packages else packages[0]
    return first, [p for p in packages if p != first]


def _later(package: str, offered: dict[str, Any]) -> dict[str, Any]:
    """A package the first use does not go on with: its controls read, as the installation offers
    it, and its book run, for the person once the first use is done."""
    book = {"operation": "RUN", "spec": {"strategy_package_id": package}}
    controls = offered.get(f"books:{package}")
    return {
        "strategy_package_id": package,
        **({"controls": controls} if controls else {}),
        "book": book,
    }


def _declared_strategy_plan(chain: _Chain, controls: dict[str, Any]) -> bool:
    """Whether the Host offered a plan with its inputs filled."""
    return isinstance((chain.offered(controls, "plan") or {}).get("experiment_document"), dict)


def _routes(controls: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """The studies the controls offer: the Risk study first once its window is named, so it runs
    beside the next component's, then each component's in the order they list the missing ones
    (a calibrated one first, as it names the Risk window). A resumed build whose calibrated study
    has ended starts its Risk study the same way. The answer's requests reach a client in their
    names' order, not the Host's."""
    order = {
        f"component:{component}": index
        for index, component in enumerate(controls.get("missing_components") or [])
    }
    offered = [
        (name, request)
        for name, request in (controls.get("next_requests") or {}).items()
        if name.startswith("component:") or (name == "risk" and controls.get("risk_windows"))
    ]
    order["risk"] = -1
    return sorted(offered, key=lambda route: order.get(route[0], len(order)))


def _waking(stop: dict[str, Any]) -> bool:
    """Whether a stop is a Codex wake's: the Host holds it, and the verb's rerun goes on."""
    return stop.get("status") == "WAKE_REGISTERED"


def _followed(
    chain: _Chain, started: dict[str, Any], studies: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """A started study followed to its end (`_Chain.followed`), its outcome recorded in
    `studies`; one whose wake is registered is still running and records none."""
    ended = chain.followed("task", started)
    task = started.get("task_id") or started.get("publication_task_id")
    for study in studies:
        if study["task_id"] == task and not (ended is not None and _waking(ended)):
            study["outcome"] = "OK" if ended is None else outcome_of(ended)
    return ended


def _after(
    chain: _Chain,
    beside: list[dict[str, Any]],
    stop: dict[str, Any] | None,
    studies: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """`stop`, once each study running beside has ended, its outcome recorded; the first of those
    that stopped when `stop` is None. A Codex wake's stop is answered at once, and so is a study
    beside whose own wake is registered: the verb's rerun follows them and answers the stop."""
    if stop is not None and _waking(stop):
        return stop
    for started in beside:
        ended = _followed(chain, started, studies)
        if ended is not None and _waking(ended):
            return ended
        stop = stop or ended
    return stop


def _read_outcomes(chain: _Chain, studies: list[dict[str, Any]]) -> list[str]:
    """Each study's outcome, read from its own Task, within the chain's allowance; the Tasks
    whose read could not finish, for the next call to read."""
    unread = []
    for study in studies:
        try:
            read = chain.send("study_outcome", {"operation": "STATUS", "task_id": study["task_id"]})
        except LocalResearchClientError:
            unread.append(study["task_id"])
            study.pop("outcome", None)  # the next call reads it from its Task
            continue
        study["outcome"] = outcome_of(read)
    return unread


def _study_order(study: dict[str, Any]) -> tuple[bool, str]:
    """A build's studies as its answer lists them: each component's by its id, then Risk's."""
    return study["component_id"] is None, study["component_id"] or ""


def _own_study(chain: _Chain, task: object, studies: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The status of the Task a refusal names, when this call or this agent session started it;
    None for no Task, or another session's."""
    if task is None:
        return None
    read = chain.send("study", {"operation": "STATUS", "task_id": task})
    by, session = read.get("submitted_by") or {}, agent_session(cli_invocation.environment())
    mine = session is not None and (by.get("vendor"), by.get("session")) == session
    return read if mine or any(study["task_id"] == task for study in studies) else None


def _started(
    chain: _Chain,
    route: dict[str, Any],
    studies: list[dict[str, Any]],
    windows: list[dict[str, Any]],
) -> dict[str, Any]:
    """One offered step planned and started; a stop carries the chain's name. A Risk study's
    sessions cover the windows the strategy controls name, from each one's formation history."""
    if route["operation"] == "MODEL_TRAINING_INPUT_PLAN":
        planned = chain.send("training_plan", route)
        prepare = chain.offered(planned, "prepare")
        if prepare is None:
            return chain.stop("training", planned)
        sent = chain.send("training", prepare)
        running = _own_study(chain, sent.get("blocking_task_id"), studies)
        if running is None:
            return sent
        # Its own study holds the preparation back: followed to its end, then asked again.
        return chain.followed("study", running) or chain.send("training", prepare)
    drafted = chain.send("study_controls", route)
    template = drafted.get("template")
    if not isinstance(template, dict):
        return chain.stop("study_controls", drafted)
    if "component_id" not in route and windows:
        sessions = template["experiment"]["sessions"]
        starts = [(w.get("formation_history") or {}).get("start") or w["start"] for w in windows]
        sessions["start"] = min(starts)
        sessions["end"] = max(sessions["end"], *(w["end"] for w in windows))
    planned = chain.send(
        "study_plan",
        {
            "operation": "EXPERIMENT_PLAN",
            "research_input_id": drafted.get("research_input_id") or drafted.get("input_id"),
            "input_binding_hash": drafted.get("input_binding_hash"),
            "experiment_document": template,
        },
    )
    run = chain.offered(planned, "run")
    if run is None:
        return chain.stop("study_plan", planned)
    started = chain.send("study", run)
    task = started.get("task_id") or started.get("publication_task_id")
    if task is None:  # refused before any Task: the stop, and nothing to carry or read
        return chain.stop("study", started)
    if any(study["task_id"] == task for study in studies):
        return started  # a study an earlier round started, reused
    studies.append(
        {
            "kind": template["experiment"]["kind"],
            "component_id": route.get("component_id"),
            "sessions": template["experiment"].get("sessions"),
            "model_lifecycle": drafted.get("model_lifecycle"),
            "task_id": task,
        }
    )
    carry = join(["--study", str(task)], shell())
    if chain.wake is not None and carry not in chain.wake[1]:  # its wake's rerun reads it
        chain.wake = (chain.wake[0], f"{chain.wake[1]} {carry}")
    return started


def _wait(client: LocalResearchClient, args: argparse.Namespace) -> dict[str, Any]:
    """`activity wait`: one waiter, one subscription, one line when its event comes (WK)."""
    if (args.task_id is None) == (args.goal_id is None):
        raise LocalResearchClientError("local_client.wait_subject_required")
    each_stage = bool(getattr(args, "each_stage", False))
    if each_stage and args.task_id is None:
        raise LocalResearchClientError("local_client.each_stage_needs_task")
    _max_wait(args.max_wait)
    subject = {"task_id": args.task_id, "goal_id": args.goal_id}
    whole_references(subject, client.workspace)
    task_id, goal_id = subject["task_id"], subject["goal_id"]
    receipt = getattr(args, "_follow_receipt", _follow_receipt)
    if task_id is not None:
        receipt(client, None, {"operation": "STATUS", "task_id": str(task_id)})
    if args.notify == "codex-queue":
        # A Codex turn ends its shell's children with it, so the Host holds the wake (R1).
        if each_stage:
            raise LocalResearchClientError("local_client.each_stage_never_wakes")
        if goal_id is not None:
            return _goal_wake_refused(client, str(goal_id))
        task: dict[str, object] = {"operation": "STATUS", "task_id": str(task_id)}
        return client.request(
            {
                "operation": "WAKE_REGISTER",
                "task_id": str(task_id),
                "wake_thread": _wake_session()[1],
                "wake_read": command(task, prefix=_entry_of(client)),
            }
        )
    if goal_id is not None:
        body = _wait_for_goal(client, str(goal_id), args.max_wait)
    else:
        document = {"operation": "STATUS", "task_id": str(task_id)}
        # The cap counts from the waiter's start, its first read included.
        deadline = _deadline(args.max_wait)
        client, status = _read_through_restarts(client, document, deadline)
        if status is None:
            body = {
                "wait_status": "MAX_WAIT_TASK_CONTINUES",
                "wait_event": wait_event(
                    "MAX_WAIT_REACHED",
                    document,
                    prefix=_entry_of(client),
                    task_id=str(task_id),
                    lifecycle=None,
                ),
            }
        else:
            body = _follow(
                client,
                status,
                args.max_wait,
                each_stage=each_stage,
                deadline=deadline,
                receipt=receipt,
            )
            if "wait_event" not in body and "failure_code" not in body:
                state = task_state(body)
                body = {
                    **body,
                    "wait_event": wait_event(
                        WAIT_EXITS.get(state or "", "ENDED"),
                        document,
                        prefix=_entry_of(client),
                        task_id=str(task_id),
                        lifecycle=state,
                    ),
                }
    return _capped(body)


def _committee_wait(client: LocalResearchClient, args: argparse.Namespace) -> dict[str, Any]:
    """Wait for what the floor addresses to this member (`for_you`): revealed stances, a
    challenge for the PM, a reply or ruling on its message, its open turn, the settled debate or
    the close.
    """
    document = {
        "operation": "COMMITTEE_READ",
        "update_task_id": str(args.update_task_id),
        "committee_role": args.committee_role,
        "committee_key": args.committee_key,
        "committee_seen": int(args.committee_seen or 0),
        # The Host answers once the floor addresses this member, or at its long poll's end.
        "wait_seconds": HOST_WAIT,
    }
    deadline = _deadline(args.max_wait)

    def answered(read: dict[str, Any] | None) -> bool:
        # A read naming this member's own move answers; one naming a wait (WAIT_...) waits on.
        step = str((read or {}).get("next_action") or "")
        return read is not None and bool(
            outcome_of(read) != "OK"
            or read.get("for_you")
            or (step and not step.startswith("WAIT_"))
            or read.get("settled")
            or read.get("stage") == "CLOSED"
        )

    client, read = _read_through_restarts(client, document, deadline)
    body = read or {}
    while read is not None and not answered(read) and deadline - time.monotonic() > 0:
        client, read = _read_through_restarts(client, document, deadline)
        body = body if read is None else read
    return body if answered(read) else {**body, "wait_status": "MAX_WAIT_REACHED"}


QUESTION_MAX_WAIT: Final = 110
"""Seconds one wait for the person's answer lasts: under a tool call's default two minutes, so
its answer comes inside the call."""


def _decision_wait(client: LocalResearchClient, args: argparse.Namespace) -> dict[str, Any]:
    """Wait for the person's answer to one asked question, while the Workbench is open."""
    document = {
        "operation": "PENDING_DECISIONS",
        "decision_id": str(args.decision_id),
        "wait_seconds": HOST_WAIT,
    }
    deadline = _deadline(QUESTION_MAX_WAIT)
    client, read = _read_through_restarts(client, document, deadline)
    body = read or {}
    while read is not None and read.get("workbench_open") and deadline - time.monotonic() > 0:
        client, read = _read_through_restarts(client, document, deadline)
        body = body if read is None else read
    return {**body, "wait_status": "MAX_WAIT_REACHED"} if body.get("workbench_open") else body


MEMBER_MAX_WAIT: Final = 540
"""A member's printed wait's cap: under a Claude Code Bash call's ten minutes, so its answer, the
same wait again when the cap comes first, returns inside the call. An app whose own words for a
wait give another reads that one (`longest_wait`)."""


def offers_task_wait(
    operation: str | None,
    outcome: str,
    body: dict[str, Any],
    args: argparse.Namespace,
    *,
    member: bool,
) -> bool:
    """Whether an answer offers its Task's `activity wait`: a write still pending, or a read of
    a Task at work (`task_runs`), whose next move is that wait; never beside `--wait`, nor in
    place of a committee member's own wait. ``args`` are the command's own: the client's agent
    verbs have no `--wait`."""
    return bool(
        operation
        and (operation not in READ_OPERATIONS or (task_state(body) is not None and not member))
        and not getattr(args, "wait", False)
        and outcome == "PENDING"
        and task_runs(body)
    )


def _member_wait(
    args: argparse.Namespace,
    document: Mapping[str, Any],
    body: Mapping[str, Any],
    delivered: frozenset[str] | None = None,
) -> tuple[str, ...] | None:
    """A keyed member's bounded wait while its step is a wait or its own wait's cap came first,
    from the cursor past the addressed messages its printed answer delivers (`seen`): a wait
    from an older cursor would return them again at once. Given what the printed answer shows
    whole (`delivered`), the cursor stays before the first addressed message it does not, whose
    text the answer's read offer holds, so the next wait returns it."""
    fields = ("update_task_id", "committee_role", "committee_key")
    given = [document.get(f) or getattr(args, f, None) for f in fields]
    step = str(body.get("next_action") or "")
    waits = step.startswith("WAIT_") or body.get("wait_status") == "MAX_WAIT_REACHED"
    if not waits or not all(isinstance(value, str) for value in given):
        return None
    member = [str(value) for value in given]
    asked = int(document.get("committee_seen") or getattr(args, "committee_seen", 0) or 0)
    seen = member_cursor(asked, body, delivered)
    flags = ("--update", "--role", "--key")
    named = [part for flag, value in zip(flags, member, strict=True) for part in (flag, value)]
    session = agent_session(cli_invocation.environment())
    seconds = longest_wait(session[0] if session else None, MEMBER_MAX_WAIT)
    return (*named, "--seen", str(seen), "--max-wait", str(seconds))


def member_cursor(asked: int, body: Mapping[str, Any], delivered: frozenset[str] | None) -> int:
    """Where a member's next wait goes on: the floor's own cursor, or, given the messages its
    answer shows whole, before the first addressed one it does not."""
    held = [int(name[1:]) for name in body.get("for_you") or () if name not in (delivered or ())]
    left = [at for at in held if at > asked]
    if delivered is None or not left:
        return int(body.get("seen") or asked)
    return max(asked, min(left) - 1)


def _shown_question(body: Mapping[str, Any], operation: str | None) -> str | None:
    """The question the open Workbench shows beside this conversation, whose answer the asking
    agent may wait for: a goal's opening goes on without its answers."""
    if operation == "GOAL_OPEN":
        return None
    asked = body.get("person_questions")
    shown = [q for q in asked if isinstance(q, dict)] if isinstance(asked, list) else []
    return next((str(q["question_id"]) for q in shown if q.get("on_the_page") is True), None)


def own_wait(
    document: Mapping[str, Any], outcome: str, body: dict[str, Any], args: argparse.Namespace
) -> tuple[str, ...]:
    """The wait the sender of a request goes on by, as its command's words: for the answer's
    Task, a committee member's next message, or the question the open Workbench shows."""
    member = _member_wait(args, document, body)
    operation = document.get("operation")
    if offers_task_wait(operation, outcome, body, args, member=bool(member)):
        return ("activity", "wait", "--task", str(body["task_id"]))
    if member:
        return ("committee", "wait", *member)
    question = _shown_question(body, operation)
    return ("decision", "wait", "--decision", question) if question else ()


def delivered_messages(shown: Any, body: Mapping[str, Any]) -> frozenset[str]:
    """The floor messages a printed answer's data shows whole: one whose text the compact
    display cut (`_omitted`), or one past the list it kept, is not delivered. A `--section` that
    read one message's words has delivered that one."""
    shown = shown if isinstance(shown, dict) else {}
    messages = shown.get("messages")
    read = re.fullmatch(r"messages\.(\d+)\.text", str(shown.get("section")))
    if read and isinstance(shown["value"], str):
        messages = [body["messages"][int(read[1])]]
    if isinstance(messages, dict):  # a list whose tail the display left out
        messages = messages.get("preview")
    shown_whole = [
        m
        for m in (messages if isinstance(messages, list) else ())
        if isinstance(m, dict) and isinstance(m.get("id"), str)
    ]
    return frozenset(m["id"] for m in shown_whole if not isinstance(m.get("text"), dict))


def _tryout(client: LocalResearchClient, args: argparse.Namespace) -> dict[str, Any]:
    """Open the trial goal, take the steps its sentence delegates to this agent, and return the
    next step the Host offers: its prices' Task, or the review of its ranking."""
    from alphalattice.interface.local_application.goals import (  # lazy: a trial
        asks_for_a_trial,
        delegated_downloads,
    )

    opened = client.request(
        {
            "operation": "GOAL_OPEN",
            "goal_declaration": {
                "kind": "TRYOUT",
                "title": "Five-minute trial",
                "objective": args.objective or "Opened without the person's sentence.",
                "criteria": [
                    {"criterion_id": "report", "text": "A five-minute trial report is ready."}
                ],
            },
        }
    )
    goal_id = opened.get("goal_id")
    if not isinstance(goal_id, str) or outcome_of(opened) != "OK":
        return opened
    client.goal = goal_id
    if args.objective is not None and not asks_for_a_trial(args.objective):
        opened.pop("delegation", None)  # a no or a question now, whatever the saved trial was asked
    if "tryout_ranking" in opened:
        return opened  # prepared and ranked: the Host offers the review of its ranking
    plan = {"operation": "WORKSPACE_PREPARE_PLAN"}
    preparation = client.request(plan)
    downloads = delegated_downloads(preparation, goal_id) if opened.get("delegation") else ()
    for step in downloads:
        taken = client.request(step)
        persons = taken.get("failure_code") == "evidence_review.consent_beyond_delegation"
        if outcome_of(taken) != "OK" and not persons:  # a budget the person set stands
            return {**taken, "goal_id": goal_id, "preparation": preparation}
    if downloads:
        preparation = client.request(plan)
    if outcome_of(preparation) == "REFUSED":
        return {**preparation, "goal_id": goal_id, "preparation": preparation}
    offered = preparation.get("next_requests") or {}
    if downloads and "confirm" in offered:
        return {**opened, "preparation": preparation, **client.request(offered["confirm"])}
    access = (preparation.get("source_access") or {}).get("network_access") or {}
    return {
        **opened,
        "preparation": preparation,
        "next_action": preparation.get("next_action"),
        "next_requests": offered or access.get("next_requests") or {},
        # off by the person's own setting: why, and the question whose yes turns it on
        **(
            {"detail": access["detail"], "person_questions": asked}
            if (asked := preparation.get("person_questions"))
            else {}
        ),
    }


AgentStep = Callable[[LocalResearchClient, argparse.Namespace], dict[str, Any]]
AGENT_STEPS: Final[dict[str, AgentStep]] = {
    "first-use": _first_use_steps,
    "strategy-build": _build_steps,
    "book-review": _review_steps,
    "committee-wait": _committee_wait,
    "decision-wait": _decision_wait,
    "review-continue": _continue_steps,
}


def reclaim_storage(
    client: LocalResearchClient,
    confirmation: tuple[str, str, str] | None,
    source: str | None = None,
) -> dict[str, Any]:
    """Present the Host's exact plan, or the one that forgets `source`, then each missing
    workspace's own, and relay consent only for the request each one offered."""
    from alphalattice.interface.local_application.portfolio_research import (  # lazy: consent
        decision_hash,
    )

    asked_for = {} if source is None else {"source_name": source}

    def confirm(plan_hash: str, question: str, words: str) -> dict[str, Any]:
        offer = {"operation": "STORAGE_CONFIRM", "storage_plan_hash": plan_hash, **asked_for}
        return client.request(
            {
                **offer,
                "person_confirmation": {
                    "question": question,
                    "words": words,
                    "decision_hash": decision_hash(offer),
                },
            },
            **_work_wait(offer),
        )

    if confirmation is not None:
        # The person already saw this retained plan. Confirming it lets the Host
        # recheck eligibility without replacing the approved plan with a new one.
        return confirm(*confirmation)

    def ask(offered: dict[str, Any]) -> dict[str, Any] | None:
        """One offered plan, asked in the terminal; None when it offers no exact confirmation."""
        plan_hash, question = offered.get("plan_hash"), offered.get("ask_now")
        offer = {"operation": "STORAGE_CONFIRM", "storage_plan_hash": plan_hash, **asked_for}
        if offered_requests(offered).get("confirm") != offer or not isinstance(question, str):
            return None
        stderr = cli_invocation.stream(error=True)
        print(
            answer_json(
                {field: offered[field] for field in _RECLAIM_FIELDS if field in offered},
                default=_json_value,
            ),
            file=stderr,
        )
        print(f"{question} [y/N] ", end="", file=stderr, flush=True)
        words = sys.stdin.readline().rstrip("\r\n")
        if words.strip().casefold() not in {"y", "yes", "是", "同意"}:
            return {"status": "DECLINED", "plan_hash": plan_hash, "deleted_paths": 0}
        return confirm(str(plan_hash), question, words)

    asked_plan = {"operation": "STORAGE_PLAN", **asked_for}
    plan: dict[str, Any] = client.request(asked_plan, **_work_wait(asked_plan))
    missing, status = plan.get("missing_workspaces") or [], plan.get("status")
    # Nothing to delete, so nothing to ask.
    clean = {"status": status, "plan_hash": plan.get("plan_hash"), "deleted_paths": 0}
    if status == "NOTHING_TO_CLEAN" and not missing:
        return clean
    if status not in {"NOTHING_TO_CLEAN", "CONFIRMATION_REQUIRED"} or (
        not cli_invocation.interactive()
    ):
        return plan
    files = clean if status == "NOTHING_TO_CLEAN" else ask(plan)
    if files is None:
        return plan
    if not missing:
        return files
    decided = {
        row["workspace_id"]: {"plan_hash": row.get("plan_hash")} | (ask(row) or row)
        for row in missing
    }
    asked = [*([] if files is clean else [files]), *decided.values()]
    # The command's own outcome: a yes the Host refused, with its way on, before what was done.
    first = min(asked, key=lambda a: (not refused(a), a.get("status") != "COMPLETED"))
    return files | first | {"missing_workspaces": decided}


_RECLAIM_FIELDS: Final = (
    *("plan_hash", "targets", "relinks", "reclaimable_bytes", "retained_bytes"),
    *("workspace_id", "name", "missing_since", "last_folder"),
    *("results", "results_bytes", "backup_bytes"),
    *("source", "files", "backups"),
)
"""What the terminal shows of a plan before its question."""


_HANDED_OUT: Final = {
    "DISPATCH_ANALYSTS": ("alphalattice_evidence_analyst", "<pack assignment>"),
    "DISPATCH_CRO": ("alphalattice_cro", "<bundle path and answer file>"),
    "START_THE_MEMBERS_THEN_SEND_YOUR_STANCE": ("alphalattice_committee_cro", ""),
}
"""The role each step starts and what the lead assigns it: nothing where the step only names the
agents, whose own bundle answers carry their calls."""


def handed_out(body: Mapping[str, Any]) -> tuple[str, str] | None:
    """The role an answer hands a bundle to, and what the lead assigns it."""
    if step := _HANDED_OUT.get(str(body.get("next_action"))):
        return step
    if body.get("status") != "AGENT_BUNDLE_READY" or not (seat := body.get("agent_role")):
        return None
    card = "evidence_analyst" if seat == "ANALYST" else str(seat).lower()
    return str(body.get("agent_type") or f"alphalattice_{card}"), "<bundle path and answer file>"


def run(
    args: argparse.Namespace,
    *,
    document_override: dict[str, Any] | Callable[[], dict[str, Any]] | None = None,
    document_form: Callable[[Mapping[str, Any]], dict[str, Any]] | None = None,
    before_send: Callable[[dict[str, Any]], None] | None = None,
    after_send: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any] | None] | None = None,
) -> int:
    """Print the envelope; lazy documents share errors, before/after_send observe transport."""
    started = time.perf_counter()
    command_head = answer_head(args)
    allowance = _PrintAllowance(read_bound(args), head=command_head is not None)
    counted = _PRINT.set(allowance)  # this command's print, from line 1
    body: dict[str, Any] | None = None
    observation: dict[str, Any] | None = None
    saved_output: list[Path | None] = [None]
    replaced_output = False
    document: dict[str, Any] = (
        {"operation": getattr(args, "operation", None)}
        if callable(document_override)
        else dict(document_override or {})
    )
    display_view = args.view or "compact"
    listed = bool(getattr(args, "list_next", False))
    next_from = int(getattr(args, "next_from", 0) or 0)
    selected: dict[str, Any] = {}  # the --section part, once read from the answer
    owned: dict[str, Any] = {}  # the owner's whole answer, as --output saves it
    saved_declaration: list[Path] = []  # the --save-declaration file, once written
    page: dict[str, Any] = {}  # a dated delivery's page, saved for the person

    def answered(client: LocalResearchClient, outcome: Outcome, **extra: Any) -> int:
        """Print the owner's answer in its envelope, ``extra`` beside it; return its exit code."""

        assert body is not None
        short = partial(short_references, unique=_unique_prefixes(client.workspace))
        head = None if _is_profile(body) else command_head
        closed_goal = body.get("failure_code") == "goal.closed_open_a_follow_up"
        options = _kept_options(client, display_view, keep_goal=not closed_goal)
        offered = _to_judge(body) if head is not None and not saved_declaration else body
        commands = _next_commands(offered, client.workspace, listed=listed, options=options)
        if isinstance(own := body.get("next_commands"), dict):  # the owner wrote them whole
            commands = {**own, **(commands or {})}
        if saved_declaration and commands and "complete" in commands:
            # The goal's completion is the declaration just saved, filled in and sent from its
            # file: never a request cut from this answer's text.
            complete = offered_requests(offered).get("complete", {})
            if complete.get("operation") == "GOAL_SUBMIT":
                sent = (
                    "goal",
                    "submit",
                    str(complete["goal_id"]),
                    "--revision",
                    str(complete["goal_hash"]),
                    "--file",
                    str(saved_declaration[0].resolve()),
                )
                commands["complete"] = join([*entry(client.workspace, options), *sent], shell())
        task_id = body.get("task_id")
        member_wait = _member_wait(args, document, body)
        if onward := own_wait(document, outcome, body, args):
            wait = (*entry(client.workspace, options), *onward)
            commands = {"wait": join(list(wait), shell()), **(commands or {})}
        next_command = body.get("next_command")
        if body.get("next_action") == _STILL_RUNNING["next_action"]:
            event = body.get("wait_event") or {}
            goal = event.get("goal_id")
            task = event.get("task_id") or task_id
            if not (commands or {}).get("wait") and not member_wait:
                cap = getattr(args, "max_wait", None)
                capped = ("--max-wait", f"{cap:g}") if isinstance(cap, int | float) else ()
                if goal or task:
                    subject = ("--goal", str(goal)) if goal else ("--task", str(task))
                    wait = (
                        *entry(client.workspace, options),
                        "activity",
                        "wait",
                        *subject,
                        *capped,
                    )
                    commands = {**(commands or {}), "wait": join(list(wait), shell())}
                elif event.get("feature_trial_id") and event.get("read"):
                    trial_wait = " ".join((event["read"], "--wait", *capped))
                    commands = {**(commands or {}), "wait": trial_wait}
            if next_command is None:
                next_command = (commands or {}).get("wait") or (commands or {}).get("run")
        continuation = (body.get("first_use") or {}).get("continuation")
        if continuation:
            if body.get("next_command") is None:
                next_command = continuation
            else:
                commands = {**(commands or {}), "first_use": continuation}
        templates = _next_commands(
            offered, client.workspace, listed=listed, left=True, options=options
        )
        recovery = None if next_command else body.get("failure_code")
        first_use, asked = args.command == "first-use", document.get("operation")
        detail = None
        if first_use and _host_may_hold_work(recovery, sent_work):
            next_command = _first_use_resume(client, args)
            prior = body.get("detail") or client_refusal(str(recovery)).detail
            detail = f"{worded(prior)} {worded('local_client.first_use_resume_safe')}"
        elif recovery == "goal.directions_first":  # nothing ran, and the caller's own line does now
            next_command = LINE_AGAIN.get()()
        elif (first_use or asked in _SENT_AGAIN - READ_OPERATIONS) and (
            recovery == "catalog.replace_blocked"
            and not (body.get("next_commands") or body.get("next_requests") or commands)
            and not templates
        ):  # the same line goes on once the file is let go; a read would only read the stop again
            prefix = _entry_of(client)
            next_command = (
                _first_use_resume(client, args) if first_use else command(document, prefix=prefix)
            )
        repair = body.get("next_templates")  # the owner's own whole request, sent as printed
        repair = repair if isinstance(repair, dict) else {}
        told = {k: v for k, v in body.items() if k != "next_templates"} if repair else body
        if outcome == "OK":  # what waits for a person's yes is the command that sends it
            repair = {
                name: whole for name, whole in repair.items() if name not in (templates or {})
            }
        offers = templates
        # A head gives the way on as the command that is run; its request stays at its path.
        ways = (repair, templates or {}) if head is not None else (templates or {}, repair)
        templates = {**ways[0], **ways[1]} or None
        listing = {"next_commands": commands, "next_templates": templates} if listed else None
        viewed = selected or listing
        compact = head is None and (display_view == "compact" or _is_profile(body))
        answer = envelope(
            request=document,
            operation=document.get("operation") or args.command,
            outcome=outcome,
            body=body,
            elapsed_seconds=time.perf_counter() - started,
            detail=detail,
            display=viewed or ({} if compact else None),
            next_commands=commands,
            next_templates=templates,
            **(
                {"retry_after_at": body.get("retry_after_at")}
                if body.get("next_action") == "WAIT_FOR_PROVIDER_THEN_RESUME_PREPARATION"
                else {}
            ),
            **({"next_command": next_command} if next_command is not None else {}),
            context=_context(client.workspace, client.goal, body, purpose=client.workspace_purpose),
            **output_fields(saved_output[0], replaced=replaced_output),
            **page,
            **(
                {"declaration_file": str(saved_declaration[0].resolve())}
                if saved_declaration
                else {}
            ),
            **extra,
        )
        if listing is not None and not selected:
            if compact:
                answer.update(dict.fromkeys((*_NEXT_KEYS, "next_left")))
            elif next_from:
                answer["data"] = _listing_page(listing, next_from, None)[0]
        budget = answer_budget()  # envelope, offers and data together, after the progress
        repair_left: list[str] = []
        if compact:
            if repair and not listed:
                answer["next_templates"] = offers
            _hold_next(answer, next_share(budget))
            if repair and not listed:  # whole beside the refusal's words, or named as left out
                around = _size(short({**answer, "data": None}))
                room = budget - around - len(_FULL_RESPONSE) - 160 - _size(told)
                fits = _listing_page({"next_templates": repair}, 0, room)[0]["next_templates"] or {}
                answer["next_templates"] = {**(answer["next_templates"] or {}), **fits} or None
                repair_left = [f"next_templates.{n}" for n in repair if n not in fits]
            # Envelope and body that fit together print whole (compact_display's test); only a
            # refusal that does not fit holds the envelope's error_info to its share.
            if isinstance(answer.get("error_info"), dict):
                around = _size(short({**answer, "data": None}))
                if around + _size(body) + len(_FULL_RESPONSE) + 160 > budget:
                    answer["error_info"] = bounded_error_info(
                        answer["error_info"], min(ERROR_INFO_BYTES, budget // 4)
                    )
        if compact and listing is not None and not selected:
            room = max(_DATA_FLOOR_BYTES, budget - _size(short({**answer, "data": None})))
            answer["data"], answer["next_left"], omitted = _listing_page(listing, next_from, room)
            if omitted:
                answer.update(omitted_sections=omitted, full_response=_FULL_RESPONSE)
        if compact and (selected or not viewed):
            room = max(_DATA_FLOOR_BYTES, budget - _size(short({**answer, "data": None})))
            if not viewed:
                answer.update(
                    compact_display(
                        told,
                        budget=room,
                        whole=outcome in {"REFUSED", "INVALID_INPUT"}
                        or document.get("operation") in FIGURES,  # a tool's answer is short
                    )
                )
                answer["omitted_sections"] = [*answer["omitted_sections"], *repair_left]
            elif _size(selected) > room:
                cut = compact_display(selected["value"], budget=room, section=selected["section"])
                answer.update({**cut, "data": {**selected, "value": cut["data"]}})
        messages = (
            answer_heads.addressed(body, measure=_size)
            if head is not None and args.command == "committee-wait"
            else None
        )
        if member_wait and answer.get("next_commands"):
            # The cursor follows what this answer prints: a head's messages, or the summary view's
            # own projection, the renderer its line reads with (`READ_VIEW`).
            shown, render = answer["data"], READ_VIEW.get()[2]
            if messages is not None:
                shown = {"messages": messages[0]}
            elif display_view == "summary" and render is not None:
                shown = render(answer, default=_json_value)["data"]
            if printed := _member_wait(args, document, body, delivered_messages(shown, body)):
                wait = (*entry(client.workspace, options), "committee", "wait", *printed)
                # The words left of a message that alone is too long are what the next wait reads.
                left = messages[1] if messages is not None else []
                wait += ("--section", left[0]) if left and left[0].endswith(".text") else ()
                answer["next_commands"] |= {"wait": join(list(wait), shell())}
        _profile_hint(answer, body)
        if args.command == "first-use" or LEAD_STEP.get():
            from alphalattice.interface.local_application.lead_steps import (  # lazy: a first use
                by_server,
            )

            answer = by_server(
                answer,
                first_use=args.command == "first-use",
                workspace=client.workspace,
                goal=client.goal,
            )
        if head is not None:
            held = answer["data"] if isinstance(answer.get("data"), Mapping) else {}
            sizes = answer_heads.weigh(held, head, measure=_size)  # once for both layouts
            shown = _headed(answer, head, args, messages, sizes, short=short)
            if (
                head.kept_by
                and shown["omitted_sections"]
                and saved_output[0] is None
                and cli_invocation.whole_answer() is None
                and "local_failure" not in extra
            ):  # nothing reads this answer again: its own file keeps the parts it names
                name = head.kept_by.rpartition(".")[2]
                of = answer_heads.at(owned, head.kept_by) or document.get(name)
                stem = "-".join((*args.command_words, *([Path(str(of)).name] if of else ())))
                path = client.workspace / "output" / "answers" / f"{stem}.json"
                _save_output(path, owned, "json", replace=True)
                saved_output[0] = path
                answer.update(output_fields(path))
                shown = _headed(answer, head, args, messages, sizes, short=short)
            print(printed_json(_laid_out(shown, answer_budget()), default=_json_value))
            return EXIT_CODES[answer["outcome"]]
        shown = display_answer((short if compact else _same)(answer), default=_json_value)
        if (
            display_view == "summary"
            and document.get("operation") == "ANALYST_READS_SET"
            and body.get("next_action") == "DISPATCH_ANALYSTS"
            # The checkpoint, or a part of it, left to its full answer: saved, so its pointer reads.
            and any(part.startswith("checkpoint") for part in shown.get("omitted_sections", ()))
            and saved_output[0] is None
            and "local_failure" not in extra
        ):
            road = UUID(body["road_id"])
            checkpoint = int(body["checkpoint_seq"])
            path = client.workspace / "output" / str(road) / f"analyst-dispatch-{checkpoint}.json"
            _save_output(path, body, "json")
            saved_output[0] = path
            answer.update(output_fields(path))
            shown = display_answer(answer, default=_json_value)
        shown = _laid_out(_within_print(shown, args), budget if compact else None)
        print(printed_json(shown, default=_json_value))
        return EXIT_CODES[answer["outcome"]]

    sent_work = _SentWork()
    sent_token = _SENT_WORK.set(sent_work)
    client: LocalResearchClient | None = None
    try:
        if not 0 < args.request_timeout <= 600:
            raise LocalResearchClientError("local_client.request_timeout_outside_0_600")
        if next_from < 0 or (next_from and not listed):
            raise LocalResearchClientError("local_client.next_from_invalid")
        if sum(getattr(args, field, None) == Path("-") for field in ("file", "from_response")) > 1:
            raise LocalResearchClientError("local_client.document_multiple_stdin_sources")
        output = getattr(args, "output", None)

        def sending() -> dict[str, Any]:  # read once: its file may be the input stream
            nonlocal document, document_override
            if callable(document_override):
                document = document_override = document_override()
            elif document_override is None and args.command == "request":
                document = document_override = _next_request(args)
            return document

        replaced_output = output_replacement(
            output,
            line=getattr(args, "command_line", ()),
            stdin=reads_stdin(args),
            sending=sending,
        )
        attach = (
            LocalResearchClient
            if (document.get("operation") or getattr(args, "operation", None))
            in {"HOST_STOP", "REFLECTION_READ"}
            else attached
        )
        client = attach(
            args.workspace, timeout=args.request_timeout, goal=getattr(args, "goal", None)
        )
        args._follow_receipt = partial(
            _follow_receipt,
            output=output,
            format=args.format,
            saved=saved_output,
            replace=replaced_output,
        )
        routed_bundle = getattr(args, "answer_bundle", None)
        if routed_bundle is not None:
            _authorize_bundle_answer(client, routed_bundle, _deadline(args.request_timeout))
        if callable(document_override):
            document = document_override()
        if args.command == "activity-wait":
            body = _wait(client, args)
        elif args.command == "storage-reclaim":
            body = reclaim_storage(client, args.storage_reclaim_confirmation, args.source_name)
        elif args.command == "tryout":
            body = _tryout(client, args)
        elif args.command in AGENT_STEPS:
            body = AGENT_STEPS[args.command](client, args)
        else:
            if document_override is None:
                document = _next_request(args)
            storage_read = document.get("operation") == "STATUS" and (
                document.get("status_section") == "storage"
                or (getattr(args, "section", None) or "").partition(".")[0] == "storage"
            )
            if storage_read:
                document = dict(document)
                if args.wait:
                    document.pop("status_section", None)
                else:
                    document["status_section"] = "storage"
            if (
                document.get("operation") == "REPORT"
                and document.get("portfolio_session")
                and args.format != "json"
            ):
                raise LocalResearchClientError("local_client.dated_position_requires_json")
            if document.get("operation") == "AGENT_ANSWER_SUBMIT":
                folder = document.get("bundle_directory")
                if isinstance(folder, str) and (
                    routed_bundle is None
                    or resolved_path(Path(folder)) != resolved_path(routed_bundle)
                ):
                    _authorize_bundle_answer(client, Path(folder), _deadline(args.request_timeout))
            if before_send is not None:
                before_send(document)
            if args.wait and document.get("task_id"):
                args._follow_receipt(
                    client, None, {"operation": "STATUS", "task_id": document["task_id"]}
                )
            directory = _bundle_directory(document)
            run_sent_at = utc_now() if args.wait and document.get("operation") == "RUN" else None
            if document.get("operation") == "ROAD_RUN":
                deadline = _deadline(getattr(args, "max_wait", None))
                thread = _wake_thread(_Chain(client, "road", deadline), args)
                body = road_run(client, document, deadline, wake_thread=thread)
            else:
                body, _raw = (
                    client.report_html(str(document.get("result_hash")))
                    if document.get("operation") in {"REPORT", "EXPORT"} and args.format == "html"
                    else client.exchange(
                        document, **_work_wait(document, getattr(args, "max_wait", None))
                    )
                )
            if after_send is not None:
                observation = after_send(document, body)
            body = named_read(document, body)  # the full read's selectors, saved for --from
            if document.get("operation") == "ACTIVITY_RECENT":
                body = _with_read_commands(body, _entry_of(client))
            if args.wait:

                def rebind(replacement: LocalResearchClient) -> None:
                    nonlocal client
                    client = replacement

                max_wait = getattr(args, "max_wait", None)
                deadline = _deadline(max_wait)
                body = _follow(
                    client,
                    body,
                    max_wait,
                    deadline=deadline,
                    receipt=args._follow_receipt,
                    rebind=rebind,
                    run_sent_at=_attempt_began(body, run_sent_at),
                )
                remaining = deadline - time.monotonic()
                if (
                    storage_read
                    and remaining > 0
                    and body.get("status") != "REFUSED"
                    and "storage" not in body
                ):
                    document = {**document, "status_section": "storage"}
                    storage_answer = client.request(document, timeout=remaining)
                    if "storage" in storage_answer:
                        body = {**body, "storage": storage_answer["storage"]}
            if (
                document.get("operation") == "AGENT_BUNDLE_PREPARE"
                and body.get("status") == "AGENT_BUNDLE_READY"
            ):
                if directory is None:
                    held = body.get("bundle_directory")
                    if not isinstance(held, str) or not Path(held).is_absolute():
                        raise LocalResearchClientError("local_client.bundle_response_invalid")
                    directory = Path(held).resolve()
                    if not path_spelling(directory).is_relative_to(resolved_path(client.workspace)):
                        raise LocalResearchClientError("local_client.bundle_response_invalid")
                body = _write_bundle(directory, body, client.workspace, prefix=_entry_of(client))
        body = _capped(body)
        as_page = output if getattr(args, "format", "json") == "html" else None
        replace = replaced_output or saved_output[0] is not None
        if as_page is not None:
            try:
                _save_output(as_page, body, "html", replace=replace)
            except LocalResearchClientError:  # what prints instead names a page, never its text
                body, _unwritten = pages_apart(client.workspace, document, body, {})
                raise
        page.update(report_page(client.workspace, document, body, as_page))
        body, unwritten = pages_apart(client.workspace, document, body, page)
        owned = body
        if unwritten:  # the owner's outcome stands, its page's failure beside it
            raise LocalResearchClientError("local_client.page_write_refused")
        if (whole := cli_invocation.whole_answer()) is not None:  # as --output saves it
            whole[:] = [saved_answer_json(body)]
        if output is not None and as_page is None:
            # The owner's whole answer, a refusal and its recovery offers included.
            _save_output(output, body, getattr(args, "format", "json"), replace=replace)
        saved_output[:] = [output or saved_output[0]]
        if getattr(args, "declaration", None) is not None:
            _save_declaration(args.declaration, body)
            saved_declaration.append(args.declaration)
        if observation is not None:
            body = {**body, **observation}
        if getattr(args, "section", None):
            # Report an unavailable section beside the owner's outcome.
            selected.update(answer_part(body, str(args.section)))
        if (step := handed_out(body)) is not None:
            from alphalattice.interface.local_application.plain_agents import (  # lazy: a bundle
                own_part,
                plain_dispatch,
                session_tool,
            )

            # What --output saved stays the owner's; this session's own tool decides what it reads.
            session = agent_session(cli_invocation.environment())
            body = (
                own_part(body)
                if session is not None and one_agent(session[0])
                else plain_dispatch(body, step, session_tool(session))
            )
        told: dict[str, Any] = {}
        if document_form is not None and refusal_code(body) in DOCUMENT_REFUSALS:
            told = document_form({key: document[key] for key in document if key != "operation"})
        return answered(client, outcome_of(body), **told)
    except LocalResearchClientError as error:
        code = str(error)
        failed_document = error.transport_request or document
        actual_timeout = (
            args.request_timeout if error.transport_timeout is None else error.transport_timeout
        )
        failed = (code, failed_document, error.__cause__, actual_timeout, body is not None)
        refusal, transport = failure_with_hosts(
            *failed, Path(args.workspace), sent_work=sent_work.latest
        )
        if body is not None and client is not None:
            # A local failure preserves the owner's outcome and admitted Task's receipt
            # , so the agent inspects it without resending admitted work.
            wanted = getattr(args, "output", None)
            if wanted is not None and saved_output[0] is None and not wanted.exists():
                with suppress(LocalResearchClientError):
                    _save_output(wanted, body, getattr(args, "format", "json"))
                    saved_output[:] = [wanted]
            return answered(
                client,
                outcome_of(body),
                local_failure={
                    "failure_code": code,
                    "detail": refusal.detail,
                    "next_action": refusal.next_action,
                    **transport,
                    **(
                        {"sections": _section_parts(body, str(args.section))}
                        if code.startswith("local_client.section_unknown:")
                        else {}
                    ),
                },
            )
        if code == ROAD_WAIT_EXPIRED and client is not None:
            prefix = _entry_of(client)
            if args.command == "first-use":
                # The server's next call returns the whole answer itself.
                continuation = (
                    _first_use_resume(client, args, save_answer=True)
                    if LEAD_STEP.get() is None
                    else None
                )
            elif args.command in AGENT_STEPS:
                continuation = _rerun(prefix, args)
            else:
                continuation = command(document, prefix=prefix)
            body = {
                "status": "MAX_WAIT_REACHED",
                "failure_code": code,
                "detail": refusal.detail,
                "next_action": refusal.next_action,
                "next_command": continuation,
                **transport,
            }
            return answered(client, refusal.outcome, wait_status=body["wait_status"])
        if (
            code == DELIVERY_LOST
            and client is not None
            and isinstance(error.__cause__, TimeoutError)
            and "next_requests" in transport  # never a keyed submission, which has its own words
        ):  # the same request where it is safe, else the read that finds the work
            prefix, operation = _entry_of(client), failed_document.get("operation")
            again, flow = operation in _SENT_AGAIN, args.command in AGENT_STEPS
            read = (
                failed_document
                if again
                else cast(dict[str, Any], transport["next_requests"]["read"])
            )
            transport["next_command"] = (
                _first_use_resume(client, args)
                if args.command == "first-use"
                else _rerun(prefix, args)
                if flow
                else command(read, prefix=prefix)
            )
            if flow or (again and operation not in READ_OPERATIONS):
                transport["next_requests"] = {"retry" if again else "read": read}
                del transport["guidance"]
                refusal = refusal._replace(
                    next_action="SEND_THE_OFFERED_REQUEST",
                    detail=refusal.detail
                    if refusal.outcome == "NO_ANSWER"
                    else host_checked(
                        str(worded("local_client.host_silent")), Path(args.workspace)
                    ),
                )
        elif (
            _host_may_hold_work(code, sent_work)
            and client is not None
            and args.command == "first-use"
            and "read" in transport.get("next_requests", {})
        ):
            transport["next_command"] = _first_use_resume(client, args)
            refusal = refusal._replace(
                detail=f"{refusal.detail} {worded('local_client.first_use_resume_safe')}"
            )
        form: dict[str, Any] = {}
        if document_form is not None and code in DOCUMENT_REFUSALS:
            form = document_form({key: document[key] for key in document if key != "operation"})
        detail = refusal.detail
        if form:
            detail = f"{detail} {worded('local_client.call_form.detail')}"
        failed_answer = envelope(
            operation=document.get("operation") or args.command,
            request=document,
            outcome=refusal.outcome,
            body=None,
            elapsed_seconds=time.perf_counter() - started,
            status="REFUSED",
            failure_code=code,
            detail=detail,
            next_action=refusal.next_action,
            next_requests=transport.pop("next_requests", None),
            next_commands=transport.pop("next_commands", error.next_commands),
            context=_context(
                args.workspace,
                getattr(args, "goal", None),
                purpose=None if client is None else client.workspace_purpose,
            ),
            **client_recovery_fields(error),
            **transport,
            **form,
        )
        if command_head is not None and _size(failed_answer) >= answer_budget():
            short = partial(short_references, unique=_unique_prefixes(Path(args.workspace)))
            failed_answer = _headed(failed_answer, command_head, args, short=short)
        print(answer_json(_within_print(failed_answer, args), default=_json_value))
        return EXIT_CODES[refusal.outcome]
    except WorkspaceDataRootRefusal:
        raise  # the entry that bound the root words it
    except ValueError:
        # Pydantic errors may contain the document; never echo it.
        code = "local_client.request_invalid"
        refusal = client_refusal(code)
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
                ),
            )
        )
        return EXIT_CODES[refusal.outcome]
    finally:
        _SENT_WORK.reset(sent_token)
        _PRINT.reset(counted)
        if (summary := allowance.summary()) is not None:
            _progress_line(summary)
