"""The CLI's answer, the same shape for every command.

Every command prints one envelope: the operation, an `outcome` of five, the owner's status,
the owner's body under `data`, its failure code, its words and its next requests, and how
long the command took. The exit code is `outcome`'s, one for one, so a script or an Agent
branches on it without reading the body: 0 OK, 1 INVALID_INPUT (the request never reached an
owner), 2 REFUSED, 3 PENDING (work continues), 4 NO_HOST (no Host answered), 5 NO_ANSWER (the
Host is up and its answer did not come inside the client's wait). The owner's own
status stays in `data`, unchanged; the CLI renders the owners' words and computes nothing of
its own. A refusal the client raises itself is read from one table: its outcome, the next
action and the words.
"""

from __future__ import annotations

import ast
import functools
import itertools
import json
import os
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, Literal, NamedTuple, TypedDict
from urllib.parse import quote
from uuid import UUID

from alphalattice.capabilities.domain_contracts.environment import package_versions
from alphalattice.capabilities.domain_contracts.project_layout import (
    BUNDLE_WORKSPACE as BUNDLE_WORKSPACE,
)
from alphalattice.capabilities.domain_contracts.project_layout import (
    REFUSAL_WORDS_RESOURCE,
    WorkspaceDataRootRefusal,
    held_serve_data_root,
    project_asked_in,
    resolve_playpen_root,
    runtime_json,
    workspace_in_project,
)
from alphalattice.capabilities.domain_contracts.project_layout import (
    WorkspacePurpose as WorkspacePurpose,
)
from alphalattice.interface.local_application import cli_invocation, message_catalog
from alphalattice.interface.local_application.cli_invocation import (
    ANSWER_USES_UTF8,
    CLI_CALL,
)
from alphalattice.interface.local_application.cli_invocation import command_prefix as command_prefix
from alphalattice.interface.local_application.cli_refused import refused as refused
from alphalattice.interface.local_application.message_catalog import catalog_words, filled
from alphalattice.interface.local_application.portfolio_research_fields import (
    STRATEGY_JUDGE_ENTRY_FIELDS,
)
from alphalattice.interface.local_application.request_offers import (
    STAND_IN,
    _powershell,
)
from alphalattice.interface.local_application.request_offers import (
    bundle_command as bundle_command,
)
from alphalattice.interface.local_application.request_offers import (
    join as join,
)
from alphalattice.interface.local_application.request_offers import (
    offered_requests as offered_requests,
)
from alphalattice.interface.local_application.request_offers import (
    one_shell as one_shell,
)
from alphalattice.interface.local_application.request_offers import (
    shell as shell,
)
from alphalattice.interface.local_application.thin_cli import (
    AGENT_SESSION_VARIABLES as AGENT_SESSION_VARIABLES,
)
from alphalattice.interface.local_application.thin_cli import (
    CLIENT_HEADER as CLIENT_HEADER,
)
from alphalattice.interface.local_application.thin_cli import (
    CONTACT_TIMEOUT,
    DELIVERY_LOST,
    HOST_ABORTED,
    HOST_RESIDENT_INVALID,
    OPENING,
    TREE_MEMORY_LIMIT,
    agent_session_values,
)
from alphalattice.interface.local_application.thin_cli import (
    INSTANCE_HEADER as INSTANCE_HEADER,
)
from alphalattice.interface.local_application.thin_cli import (
    MAXIMUM_REQUEST_BODY_BYTES as MAXIMUM_REQUEST_BODY_BYTES,
)
from alphalattice.interface.local_application.thin_cli import (
    WORKSPACE_HEADER as WORKSPACE_HEADER,
)
from alphalattice.kernel.config import AGENT_HOSTS, LEGACY_BINDING_APP, agent_app, data_root
from alphalattice.kernel.door import (
    SCHEMA_VERSION as SCHEMA_VERSION,
)
from alphalattice.kernel.door import Outcome as Outcome
from alphalattice.kernel.door import cli_answer

if TYPE_CHECKING:
    from argparse import ArgumentParser

    from alphalattice.interface.local_application.questions import AnalystReadLimit


def _schema_branches(
    spec: Mapping[str, Any], definitions: Mapping[str, Any]
) -> list[Mapping[str, Any]]:
    """Resolve the canonical schema's local reference and union alternatives."""
    if "$ref" in spec:
        spec = definitions.get(spec["$ref"].removeprefix("#/$defs/"), {})
    options = spec.get("anyOf", spec.get("oneOf"))
    return (
        [part for option in options for part in _schema_branches(option, definitions)]
        if options
        else [spec]
    )


def schema_error_path(
    path: tuple[Any, ...], schema: Mapping[str, Any]
) -> tuple[list[Any], list[str]]:
    """Keep declared locations and name the schema properties at an undeclared key."""
    definitions = schema.get("$defs", {})
    nodes, field = [schema], []
    accepted: list[str] = []
    for part in path:
        choices = [choice for node in nodes for choice in _schema_branches(node, definitions)]
        if isinstance(part, int):
            known = [item["items"] for item in choices if isinstance(item.get("items"), dict)]
        else:
            known = [
                item["properties"][part] for item in choices if part in item.get("properties", {})
            ]
        nodes = known or [
            item["additionalProperties"]
            for item in choices
            if isinstance(item.get("additionalProperties"), dict)
        ]
        if isinstance(part, str) and not nodes:
            properties = {key for item in choices for key in item.get("properties", {})}
            if properties:
                accepted = sorted(properties)
        field.append(part if known else "<unrecognized>")
    return field, accepted


def error_projection(
    body: Mapping[str, Any],
    *,
    locations: list[tuple[Any, ...]] | None = None,
    schema: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Add registry-owned errors with schema-declared paths, never supplied values or text."""
    code = refusal_code(body) or body.get("latest_failure_code")
    if not isinstance(code, str):
        return {}
    row = runtime_json("config/registries/refusals.json")["entries"].get(
        (code or "").partition(":")[0], {}
    )
    if not row.get("category"):
        return {}
    carried = body.get("error_info") or {}
    fields = (
        [schema_error_path(path, schema or {}) for path in locations]
        if locations is not None
        else [
            (list(item["field"]), item.get("accepted_properties", []))
            for item in carried.get("field_violations", [])
        ]
    )
    if code == "local_client.request_invalid":
        # JSONPath's root identifies a refusal of the request document as a whole.
        fields = [(field or ["$"], accepted) for field, accepted in fields] or [(["$"], [])]
    field_words = str(worded("protocol.error.field"))
    violations = [
        {
            "field": field,
            "message_id": "protocol.error.field",
            "message": field_words.format(field=".".join(map(str, field))),
            **({"accepted_properties": accepted} if accepted else {}),
        }
        for field, accepted in fields
    ]
    candidate = body.get("message_id", row.get("message_id"))
    declared = runtime_json("config/registries/messages.json")["entries"].get(
        candidate if isinstance(candidate, str) else "", {}
    )
    message_id = (
        candidate
        if declared.get("kind") == "MESSAGE" and not declared.get("arguments")
        else "protocol.error.summary"
    )
    return {
        "error_info": {
            "category": row["category"],
            "domain": row["owner"],
            "reason": code,
            "message_id": message_id,
            "message": str(worded(message_id)).format(reason=code),
            "field_violations": violations,
        }
    }


SURFACE_USE: ContextVar[tuple[str, ...]] = ContextVar("surface_use", default=())
READ_VIEW: ContextVar[tuple[str, tuple[str, ...], Callable[..., dict[str, Any]] | None]] = (
    ContextVar("read_view", default=("compact", (), None))
)


@functools.cache
def agent_surface_manifest() -> dict[str, Any]:
    """Read the shipped compatibility and retirement registry once per process."""
    path = resolve_playpen_root(Path(__file__)) / "config/registries/agent-surface.json"
    return json.loads(path.read_bytes())  # type: ignore[no-any-return]


def deprecation_notices(
    operation: str | None, body: Mapping[str, Any], request: Mapping[str, Any]
) -> dict[str, Any]:
    """Disclose a retired interface only when this answer actually uses it."""
    manifest = agent_surface_manifest()
    used = set(SURFACE_USE.get()) | {f"operation:{operation}"}
    if READ_VIEW.get()[0] == "full":
        used.add("view:full")
    used.update(f"answer:{operation}.{key}" for key in body)
    used.update(f"request:Request.{key}" for key in request)
    for key in ("failure_code", "refused"):
        used.add(f"refusal:{str(body.get(key, '')).partition(':')[0]}")
    message = request.get("committee_message", body.get("committee_message", body))
    if isinstance(message, Mapping):
        used.add(f"message:RULES/{message.get('kind')}")
    notices = [
        {"entry": key, **row, "reason": worded(row.get("message_id", row.get("reason")))}
        for key, row in manifest["retirements"].items()
        if key in used and row["status"] == "Deprecated"
    ]
    return {
        "surface_version": manifest["surface_version"],
        **({"deprecations": notices} if notices else {}),
    }


"""The client's wire to the Host: the connection's token, the workspace's key and the Host
instance, one header each, checked by the Host's boundary (`web.py`)."""

SECTOR_DEVELOPMENT_PUBLISH_PATH: Final = "/api/client/sector-development/publish"

MCP_APP_HEADER: Final = "X-Alphalattice-Mcp-App"
MCP_APP: ContextVar[str | None] = ContextVar("alphalattice_mcp_app", default=None)
MCP_TOOL_HEADER: Final = "X-Alphalattice-Mcp-Tool"
MCP_TOOL: ContextVar[tuple[str, tuple[str, ...]] | None] = ContextVar(
    "alphalattice_mcp_tool", default=None
)
"""The name the current MCP connection introduced itself with; observation only."""

AGENT_VENDOR_HEADER: Final = "X-Alphalattice-Agent-Vendor"
AGENT_SESSION_HEADER: Final = "X-Alphalattice-Agent-Session"
GOAL_HEADER: Final = "X-Alphalattice-Goal"
"""The agent session a request comes from and the goal it names: provenance the client
declares, never authority and never identity (LAWS ID6, OP13); a session bound to a workspace
(`session bind`) also takes it as its default, which grants nothing a named `--workspace` would
not. The Host records them beside what the request did, so a result outlives its session
and a goal holds what was done for it."""

ANALYST_DISPATCH_HEADER: Final = "X-Alphalattice-Analyst-Dispatch"
READS_ONLY_HEADER: Final = "X-Alphalattice-Session-Reads-Only"
"""Declares that the sending session's sandbox may only read, on a request that writes a review's
bundles or fetches prices: only the command knows the session's own Codex home."""

LEAD_STEP_HEADER: Final = "X-Alphalattice-Lead-Step"
"""Declares that nobody was asked to approve this request: the server sends it for a first use's
lead, and the Host takes it only under the open goal whose yes covers it. It takes nothing a
request without it is refused."""

PERSON_WORDS_HEADER: Final = "X-Alphalattice-Person-Words"
"""Declares that the command shows its session what the person said of finished work. A read the
client keeps to itself, a helper's command and a wait its app may cut short declare nothing, so
that no word is lost in one."""

LANGUAGE_HEADER: Final = "X-Alphalattice-Language"
"""The language a command words its answer in (`--lang`), for what the Host itself writes for the
person; codes, statuses and stored text stay as they are."""

TRACE_VARIABLES: Final = {"TRACEPARENT": "traceparent", "BAGGAGE": "baggage"}  # W3C, as text

_SESSION_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


def agent_session(environ: Mapping[str, str]) -> tuple[str, str] | None:
    """The one agent session a command runs in, as its host names it in the environment.

    Every reader of the session reads it here, so the session a request names and the one its
    launches count to are the same. Both vendors' variables at once is an agent started
    inside another, whose session cannot be told apart, so it names none.

    Args:
        environ: The command's environment.

    Returns:
        The vendor and the session's id; None for no session, two, or an id not a plain token.
    """
    found = [(vendor, value.strip()) for vendor, value in agent_session_values(environ).items()]
    sessions = [(vendor, value) for vendor, value in found if value]
    if len(sessions) == 1 and _SESSION_ID.match(sessions[0][1]):
        return sessions[0]
    return None


def agent_provenance_headers(environ: Mapping[str, str], goal: str | None = None) -> dict[str, str]:
    """The headers naming the agent session a command runs in, the goal it names and its trace.

    The session is `agent_session`'s; with none named, `--goal` still attributes the request.
    """
    session = agent_session(environ)
    headers: dict[str, str] = {}
    if session is not None:
        headers = {AGENT_VENDOR_HEADER: session[0], AGENT_SESSION_HEADER: session[1]}
    if goal is not None:
        headers[GOAL_HEADER] = goal
    if (app := MCP_APP.get()) is not None:
        headers[MCP_APP_HEADER] = quote(app, safe="")
    if (tool := MCP_TOOL.get()) is not None:
        headers[MCP_TOOL_HEADER] = json.dumps(tool, ensure_ascii=True, separators=(",", ":"))
    for variable, header in TRACE_VARIABLES.items():
        if (value := environ.get(variable, "")).isascii() and value.isprintable() and value:
            headers[header] = value
    return headers


@dataclass(frozen=True, slots=True)
class RequestProvenance:
    """Who sent one request, as its client declared it: an agent session and a named goal.

    `delegation` is the Host's, never a client's: the person's delegation the request acts under
    (a first-use goal's), which an owner recording who decided names. `relayed` is the
    Host's too: the request relays the person's yes, checked against its decision.
    """

    vendor: str | None = None
    session: str | None = None
    goal_id: str | None = None
    delegation: str | None = None
    relayed: bool = False
    analyst_dispatch: bool = False
    reads_only: bool = False
    lead_step: bool = False
    analyst_read_limit: AnalystReadLimit | None = None
    hears_person: bool = False
    """Whether the command shows its session what the person said (`PERSON_WORDS_HEADER`)."""
    answers: str | None = None
    """The asked question, by its id, whose answer this request carries to its owner."""

    def subject(self) -> dict[str, str]:
        """The references an activity row records for this request."""
        return {
            key: value
            for key, value in (
                ("agent_vendor", self.vendor),
                ("agent_session", self.session),
                ("goal_id", self.goal_id),
                ("delegation", self.delegation),
            )
            if value is not None
        }


def wake_vendor(caller: RequestProvenance | None, thread: str) -> str | None:
    """Bind a new app's wake to the requesting session. App-less records use the legacy queue."""
    if caller is None or caller.vendor in (None, LEGACY_BINDING_APP):
        return None
    if caller.session != thread or not agent_app(caller.vendor).supports_wake:
        raise ValueError("local_client.codex_queue_unavailable")
    return caller.vendor


def request_provenance(headers: Mapping[str, str]) -> RequestProvenance | None:
    """A request's provenance headers, read at the Host's boundary; a malformed one refused."""
    vendor = headers.get(AGENT_VENDOR_HEADER)
    session = headers.get(AGENT_SESSION_HEADER)
    goal = headers.get(GOAL_HEADER)
    if vendor is None and session is None and goal is None:
        return None
    if (vendor is None) != (session is None) or (
        vendor is not None
        and (
            vendor not in {name for name, _ in AGENT_SESSION_VARIABLES}
            or not _SESSION_ID.match(session or "")
        )
    ):
        raise ValueError("local_web.agent_session_invalid")
    if goal is not None:
        try:
            goal = str(UUID(goal))
        except ValueError as error:
            raise ValueError("local_web.goal_header_invalid") from error
    return RequestProvenance(
        vendor=vendor,
        session=session,
        goal_id=goal,
        analyst_dispatch=headers.get(ANALYST_DISPATCH_HEADER) == "1",
        reads_only=headers.get(READS_ONLY_HEADER) == "1",
        lead_step=headers.get(LEAD_STEP_HEADER) == "1",
        hears_person=headers.get(PERSON_WORDS_HEADER) == "1",
    )


LEAD_STEP: ContextVar[Mapping[str, str] | None] = ContextVar("alphalattice_lead_step", default=None)
"""The lead's step the server is running as this command (`LEAD_STEP_HEADER`); else none."""

REQUEST_PROVENANCE: ContextVar[RequestProvenance | None] = ContextVar(
    "alphalattice_request_provenance", default=None
)
"""The provenance of the request the Host's boundary is running: set by `web.py` around one
external request's handler, read where the Host records what that request did."""
BINDING_NOTICE: ContextVar[dict[str, Any] | None] = ContextVar(
    "alphalattice_binding_notice", default=None
)
"""How the Host bound this request's Session when not in its project: set by the binding owner
(`native_setup`), reset with the provenance around one request by `web.py`, and carried on its
answer as `session_binding`, never a silent failure (AUTOBIND)."""


def with_binding_notice(answer: object) -> object:
    """An answer with the binding notice its request left, if it left one."""
    notice = BINDING_NOTICE.get()
    if notice is None or not isinstance(answer, dict):
        return answer
    return {**answer, "session_binding": notice}


ANSWER_LANGUAGE: ContextVar[Literal["en", "zh"]] = ContextVar(
    "alphalattice_answer_language", default="en"
)
"""The language one command words its answer's `detail` in (`--lang`, U19): set by `cli.main`
around the command; codes, statuses and next actions stay English, for Agents."""

REQUEST_LANGUAGE: ContextVar[Literal["en", "zh"]] = ContextVar(
    "alphalattice_request_language", default="en"
)
"""The language of the command whose request the Host's boundary is running: set by `web.py` from
`LANGUAGE_HEADER` around one external request's handler, read where the Host writes a page."""
BROWSER_LANGUAGE: ContextVar[Literal["en", "zh"] | None] = ContextVar(
    "browser_display_language", default=None
)
"""The Workbench viewer's preference, which applies only to presentation."""

BOUND_WORKSPACE: ContextVar[Path | None] = ContextVar("alphalattice_bound_workspace", default=None)
"""The workspace this command's agent session is bound to (`session bind`), resolved; None when
it is bound to none. Set by `cli.main`; a printed command for this workspace leaves
`--workspace` out (`entry`), since the session's next command finds it the same way."""

type WorkspaceSource = Literal["OPTION", "BINDING", "BUNDLE", "TRYOUT", "FOLDER"]


WORKSPACE_PURPOSE_HEADER: Final = "X-Alphalattice-Workspace-Purpose"

WORKSPACE_FROM: ContextVar[WorkspaceSource] = ContextVar(
    "alphalattice_workspace_from", default="OPTION"
)
"""How the command chose its workspace, as the answer's `context` records; `FOLDER` where the line
named none and the one that stands where it was typed was read."""
READ_HERE: ContextVar[Path | None] = ContextVar("alphalattice_read_here", default=None)
"""The workspace such a line was answered from, which its answer says once."""

WORKBENCH_LINK_PATH: Final = "/api/client/workbench/link"
SCRIPT_PATH: Final = "/api/client/script"
"""Where `script run` tells the Host of a run's beginning and end."""
SCRIPT_WORKSPACE: Final = "ALPHALATTICE_SCRIPT_WORKSPACE"
"""The workspace a script's calls go to, in the environment `script run` gives its file."""
WORKBENCH_SHOW_PATH: Final = "/api/client/workbench/show"
WORKBENCH_OPEN_PATH: Final = "/api/client/workbench/open"
WORKBENCH_OFFER: ContextVar[dict[str, Any] | None] = ContextVar("cli_workbench_offer", default=None)
PERSON_WORDS: ContextVar[dict[str, Any] | None] = ContextVar("cli_person_words", default=None)
"""What the Host told this CLI invocation of the person's words on finished work, printed beside its
answer. None where the command takes none."""
LINE_AGAIN: ContextVar[Callable[[], str | None]] = ContextVar(
    "cli_line_again", default=lambda: None
)
"""The command line being answered, as its shell sends it again; None where it cannot be printed."""
"""The Host's transient Workbench offer for this CLI invocation. None means no CLI is running."""

SESSION_LAUNCHES: ContextVar[int | None] = ContextVar("alphalattice_session_launches", default=None)
"""How many CLI launches this agent session has made, this one included: set by
`cli.main` from `count_launch`, carried by every envelope as `session_launches`."""

REFUSAL_SAID: ContextVar[list[str] | None] = ContextVar("alphalattice_refusal_said", default=None)
"""Why the running command's last answer refused, as its envelope says it: `cli.main` sets the
list, each envelope writes it, and the command's call span ends with it."""

_LAUNCH_LINE: Final = b"1\n"


def count_launch(environment: Mapping[str, str] | None = None) -> int | None:
    """Count this launch for the agent session the environment names.

    Help and schema launches count as any other, so an agent reads one total against its
    budget. The count lives in the system's temporary directory, one file per session, never
    in a workspace, which the Host alone writes. The session is `agent_session`'s, so an agent
    started inside another, whose session cannot be told apart, counts to neither.

    Args:
        environment: The process environment; this process's when None.

    Returns:
        The session's launches so far, this one included; None without an agent session.
    """
    named = agent_session(cli_invocation.environment() if environment is None else environment)
    if named is None:
        return None

    folder = cli_invocation.temporary() / "alphalattice-cli-launches"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{named[0]}--{named[1].replace(':', '_')}.count"
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0)
        descriptor = os.open(path, flags, 0o644)
        try:
            os.write(descriptor, _LAUNCH_LINE)
        finally:
            os.close(descriptor)
        return path.stat().st_size // len(_LAUNCH_LINE)
    except OSError:
        return None  # an unwritable count never stops the command


_ZH_TABLE: Final = Path(__file__).parent / "assets" / "workbench-source" / "js" / "data" / "zh.js"
"""The UI owner's Chinese table, English source text to Chinese; the CLI reads it, never a copy."""

_ZH_STRING: Final = r"""(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')"""
_ZH_ENTRY: Final = re.compile(rf"^\s*({_ZH_STRING})\s*:\s*({_ZH_STRING}),?\s*$", re.M)


"""The largest request body this service will read, named rather than implied.

Most writes this product takes are one small JSON document -- a spec, a result
hash, a task id. The largest is a review's structured answer (an Analyst answer
or a CRO assessment), which travels whole in one request; the bound was raised
from 64 KiB to 128 KiB for it on 2026-09-25, at the researcher's request. Each
answer's owner still bounds the answer itself. A bound has to exist somewhere,
and a bound that is written down and checked *before* the read is the
difference between refusing an oversized request and allocating for it.
"""

ROAD_WAIT_EXPIRED: Final = "local_client.road_wait_expired"


EXIT_CODES: Final[dict[Outcome, int]] = {
    "OK": 0,
    "INVALID_INPUT": 1,
    "REFUSED": 2,
    "PENDING": 3,
    "NO_HOST": 4,
    "NO_ANSWER": 5,
}

_PENDING_DISPOSITIONS: Final = frozenset(
    {"ADMITTED", "REUSED_IN_FLIGHT", "RECOVERY_RESUBMITTED", "UPSTREAM_PROMOTION_ADMITTED"}
)
_PENDING_STATES: Final = frozenset(
    {"QUEUED", "RUNNING", "DEFERRED", "REVIEW_PENDING", "CANCEL_REQUESTED", "RECOVERY_REQUIRED"}
)
CONTROL_OPERATIONS: Final = frozenset({"CANCEL", "GOAL_ABANDON", "HOST_STOP", "ROAD_CANCEL"})
"""The operations that stop or cancel work: no ingress capacity holds one behind other work. The
thin CLI forwards none of them, so each reaches the Host under its own name."""
_REFUSED_STATES: Final = frozenset({"BLOCKED", "CANCELLED"})
STOPPED_STATES: Final = _REFUSED_STATES | {"RECOVERY_REQUIRED"}
"""A Task that moves only on a request: its answer offers that way on, never a wait or a wake."""
ACTION_STATES: Final = frozenset({"REVIEW_PENDING", "RECOVERY_REQUIRED"})
"""Pending states that wait on a request, not on time: a review to decide, a Task to recover."""
WAIT_EXITS: Final[Mapping[str, str]] = {
    **dict.fromkeys(ACTION_STATES, "NEEDS_DECISION"),
    "DEFERRED": "DEFERRED",
}
"""The pending states every waiter ends on, each with the event it names: a decision or a
recovery waits on a request, and a deferred Task on its retry time and then on its plan sent
again, which its read names (`--wait` sat on a deferral the Task never leaves by itself)."""


TASK_STATE_FIELDS: Final = ("lifecycle", "task_lifecycle", "status")
"""Where an answer names its Task's state: ``lifecycle``, ``task_lifecycle`` where its own
``status`` names something else (a data update, a review), or, as readbacks write it,
``status`` (OP18)."""


def task_state(body: dict[str, Any]) -> str | None:
    """The Task state an answer carries, wherever it names it (`TASK_STATE_FIELDS`).

    Args:
        body: The full owner answer.

    Returns:
        The first Task state named, or nothing when the answer names none.
    """
    for field in TASK_STATE_FIELDS:
        value = body.get(field)
        if isinstance(value, str) and value in _PENDING_STATES | _REFUSED_STATES:
            return value
    return None


# Each refusal code's words and way on, now from the shared resource cache (OP4).
NETWORK_ACCESS_REFUSALS: Final = frozenset(
    {
        "research_update.input_source_access_not_admitted",
        "workspace_data_update.source_access_not_admitted",
        "workspace_preparation.source_access_not_admitted",
        "evidence_review.workspace_network_not_allowed",
        "asked_names.network_not_allowed",
    }
)
"""Permission refusals whose way on reads the effective network decision (OP5, TE12)."""


_CHECKED: Final = frozenset({"asked_names.check_refused", "asked_names.prices_unusable"})
"""The refusals whose subject is the name of a check of what a price source gave."""
_CHECK: Final = "asked_names.check."
"""What begins the message id of what such a check found."""


def checks_words(refusal: str, subject: str) -> str:
    """What a refusal says for its `{subject}`: of a check of ours, by its dotted name, what it
    found, in words; any other subject as it is."""
    if refusal not in _CHECKED or "." not in subject:
        return subject
    name = subject.partition(" ")[0].rpartition(".")[2]
    known = catalog_words()
    return known.get(f"{_CHECK}{name}", known[f"{_CHECK}unnamed"])["en"]


def refusal_words(
    code: str, *, workspace: Path | None = None, now: datetime | None = None, for_stop: bool = False
) -> dict[str, Any]:
    """A refusal code's words and next action, where the table words it (OP4).

    Args:
        code: The refusal's code; what follows its first colon fills the words' `{subject}`.
        workspace: The actual control for network advice; absent context offers a read only.
        now: The Host's clock, on which a workspace's control is read.
        for_stop: Select an owner's bounded stop wording, where declared.

    Returns:
        Its ``detail`` and ``next_action``; empty for a code the table does not word.
    """
    base, _sep, subject = code.partition(":")
    found = runtime_json(REFUSAL_WORDS_RESOURCE).get(base)
    if found is None:
        return {}
    words: dict[str, Any] = {
        "detail": (
            found.get("stop_detail", found["detail"]) if for_stop else found["detail"]
        ).replace("{subject}", checks_words(base, subject)),
    }
    if "next_action" in found:
        words["next_action"] = found["next_action"]
    if found.get("message_id") and not (for_stop and "stop_detail" in found):
        words["detail"] = str(worded(found["message_id"])).replace("{subject}", subject)
        if "{version}" in str(words["detail"]):  # the installed release, from its one owner
            ((_, version),) = package_versions(("alphalattice",))
            words["detail"] = str(words["detail"]).replace("{version}", version)
    if "next_requests" in found:
        words["next_requests"] = {
            name: dict(request) for name, request in found["next_requests"].items()
        }
    if "form" in found:  # a value is the reader's to give: the command that shows its form
        said = command_prefix() if workspace is None else entry(workspace)
        words["next_commands"] = {"form": join([*said, "schema", "show", found["form"]], shell())}
    if base == "task_control.queue_full":
        words["next_requests"] = {"capacity": {"operation": "CPU_BUDGET_SHOW"}}
    if base in NETWORK_ACCESS_REFUSALS:
        from alphalattice.control.workspace_runtime.network_access import network_access

        access = network_access(workspace, now=now)
        decision = access.body(for_refusal=True)
        prefix = (
            f"The research update needs {subject}. "
            if base.startswith("research_update.")
            else "The command gave SEC consent. "
            if base == "evidence_review.workspace_network_not_allowed"
            else ""
        )
        if access.decided_by in {"OPERATOR_OFFLINE_SWITCH", "RUN_HELD_OFFLINE"}:
            words.update(
                detail=prefix + str(decision["detail"]), next_action=decision["next_action"]
            )
        elif workspace is None:
            words.update(
                detail=prefix + "Read `network show` for this workspace's effective network "
                "decision and take its named way on before retrying the refused step.",
                next_action="READ_NETWORK_ACCESS",
            )
        elif access.allowed:
            words.update(
                detail=prefix + "Network access is allowed now. Retry the refused step; "
                "its owner checks any remaining source requirements.",
                next_action=decision["next_action"],
            )
        elif workspace is not None:
            from alphalattice.interface.local_application.questions import (  # lazy: consent
                PRICES_QUESTION,
                person_question,
            )

            asked = base == "asked_names.network_not_allowed"
            code = PRICES_QUESTION if asked else "network.workspace_access"
            words["person_questions"] = [person_question(code)]
        if workspace is not None or access.decided_by != "DEFAULT":
            words["network_access"] = decision
    return words


_HELD: Final = {"workspace": {"operation": "WORKSPACE_SHOW"}, "tasks": {"operation": "TASKS"}}
_BY_CATEGORY: Final[Mapping[str, tuple[str, dict[str, dict[str, str]]]]] = {
    "INVALID_ARGUMENT": (
        "CORRECT_THE_REQUEST_BY_ITS_FORM",
        {"form": {"operation": "OPERATION_LIST"}},
    ),
    "FAILED_PRECONDITION": ("FINISH_WHAT_IS_MISSING_THEN_SEND_AGAIN", _HELD),
    "NOT_FOUND": ("NAME_WHAT_THE_WORKSPACE_HOLDS", _HELD),
    "ALREADY_EXISTS": ("GO_ON_FROM_THE_ONE_THAT_STANDS", _HELD),
    "PERMISSION_DENIED": ("ASK_THE_PERSON_WHERE_THEIR_YES_IS_MISSING", _HELD),
    "UNAVAILABLE": ("WAIT_THEN_SEND_AGAIN", _HELD),
    "RESOURCE_EXHAUSTED": (
        "WAIT_FOR_THE_WORK_THAT_RUNS_THEN_SEND_AGAIN",
        {"tasks": _HELD["tasks"], "capacity": {"operation": "CPU_BUDGET_SHOW"}},
    ),
    "ABORTED": ("READ_HOW_THINGS_STAND_THEN_SEND_AGAIN", _HELD),
    "CANCELLED": ("SEND_THE_REQUEST_AGAIN_TO_BEGIN_ANEW", _HELD),
    "DEADLINE_EXCEEDED": ("READ_THE_TASKS_BEFORE_SENDING_AGAIN", _HELD),
    "INTERNAL": ("KEEP_THE_REPORT_AND_TELL_THE_PERSON", _HELD),
}


def told_by_category(code: str, *, workspace: Path | None = None) -> dict[str, Any]:
    """What a refusal says whose code no owner words: by the category the registry gives it, what
    it left as it was, what to do, and the line that keeps a report of it for us. A code the
    registry does not know is a failure of ours; a refused disposition is a step not taken."""
    entries = runtime_json("config/registries/refusals.json")["entries"]
    unknown = "INTERNAL" if "." in code else "FAILED_PRECONDITION"
    category = entries.get(code.partition(":")[0], {}).get("category", unknown)
    action, requests = _BY_CATEGORY[category]
    prefix = command_prefix() if workspace is None else entry(workspace)
    report = [*prefix, "problem", "report", "--output", "output/problem-report.json"]
    return {
        "detail": str(worded(f"protocol.refusal.{category.lower()}")),
        "next_action": action,
        "next_requests": {name: dict(request) for name, request in requests.items()},
        "next_commands": {"report": join(report, shell())},
    }


def refusal_code(body: Mapping[str, Any]) -> str | None:
    """The code a refusal answers under.

    Its failure code or `refused` code, else a refused disposition (`REFUSED_NO_BOOK_TO_REVIEW`).

    Args:
        body: The owner's answer.

    Returns:
        The code, or None for an answer that names none.
    """
    for key in ("failure_code", "refused"):
        value = body.get(key)
        if isinstance(value, str) and value:
            return value
    for key in ("disposition", "status"):
        value = body.get(key)
        if isinstance(value, str) and value.startswith("REFUSED_"):
            return value
    return None


NETWORK_WORK: Final = frozenset(
    {
        "DATA_UPDATE_RUN",
        "EVIDENCE_INSTALL",
        "EVIDENCE_PREPARE",
        "EVIDENCE_REFRESH",
        "PORTFOLIO_UPDATE_RUN",
        "RECOVER",
        "RESEARCH_UPDATE_RUN",
        "STRATEGY_ACTIVATE",
        "STRATEGY_ACTIVATE_RUN",
        "STRATEGY_DEPLOY",
        "WORKSPACE_PREPARE_CONFIRM",
    }
)
"""The operations whose admitted Task may reach the network: market data, a preparation's
downloads, SEC filings, and a recovery that resumes any of them."""


def disclosed(
    body: dict[str, object], operation: str, network: Callable[[], dict[str, Any]]
) -> dict[str, object]:
    """An owner's answer, with its `network_use` when it admitted network work.

    While the network is on, `network_use` names whose setting allowed it and the one line said
    for it, which `ask_now` carries as the guide's one-line words. The activity row records the
    same use, so a Host-run update is disclosed too. `network` reads the control (workspace and
    clock) only for an admitted network work.
    """
    from alphalattice.control.workspace_runtime.network_access import network_access

    if operation not in NETWORK_WORK or "task_id" not in body or refused(body):
        return body
    access = network_access(**network())
    if not access.allowed:
        return body
    use = access.use()
    return {**body, "network_use": use, "ask_now": [use["words"]]}


NEEDS_A_LIST: Final = frozenset(
    {
        "analysis.no_list_prepared",
        "strategy_days.workspace_not_prepared",
        "workspace_data_update.not_configured",
    }
)
"""Refused because no list of companies is prepared: the way on is the first use, which does."""


def waited_for(code: str) -> dict[str, Any]:
    """The Task a refused admission waits for, with its read and its wait, by the code that names
    it; empty for any other code."""
    base, _, named = code.partition(":")
    if not base.endswith(".finish_or_recover_existing_task"):
        return {}
    try:
        return waits_for(str(UUID(named)))
    except ValueError:
        return {}


def waits_for(task: str) -> dict[str, Any]:
    """A Task whose end something else waits for, with its read and its wait."""
    read = {"operation": "STATUS", "task_id": task}
    return {
        "blocking_task_id": task,
        "next_requests": {"read": read, "wait": {**read, "wait_seconds": 20}},
    }


def _onward(code: str, words: Mapping[str, Any]) -> dict[str, Any]:
    """What a refusal goes on with by its code alone: its words' own requests, the read of the
    network's setting, or the Task it waits for."""
    if code.partition(":")[0] in NETWORK_ACCESS_REFUSALS:
        return {"next_requests": {"network": {"operation": "NETWORK_ACCESS"}}}
    offered = {"next_requests": words["next_requests"]} if "next_requests" in words else {}
    return offered | waited_for(code)


def worded_refusal(
    body: dict[str, Any], *, workspace: Path | None = None, now: datetime | None = None
) -> dict[str, Any]:
    """A refusal as it leaves the Host, with words and a way on (OP4).

    Its owner's words and way on, and, where the owner gave none, its code's own, else its
    category's (`told_by_category`): no refusal leaves as a bare code.

    Args:
        body: The owner's answer.
        workspace: The actual control whose effective network decision words a refusal.
        now: The Host's clock, on which that control is read.

    Returns:
        The refusal with what it lacked filled from the table; any other answer as it is.
    """
    code = refusal_code(body) if refused(body) else None
    if code is None:
        return body
    words = refusal_words(code, workspace=workspace, now=now)
    if code.partition(":")[0] in NETWORK_ACCESS_REFUSALS:
        source_access = body.get("source_network_access")
        source_ways = body.get("source_ways")
        official = source_ways.get("official") if isinstance(source_ways, Mapping) else None
        recovery = official.get("before") if isinstance(official, Mapping) else None
        current = words.get("network_access")
        if (
            code.partition(":")[0] == "evidence_review.workspace_network_not_allowed"
            and isinstance(source_access, Mapping)
            and source_access.get("network_allowed") is False
            and isinstance(current, Mapping)
            and current.get("network_allowed") is True
            and isinstance(recovery, str)
        ):
            # An opened control does not replace this Host's denied source transport.
            words.update(detail=recovery, next_action="READ_NETWORK_ACCESS")
        # Keep an owner's decoded provider needs while refreshing the actual permission.
        previous = body.get("detail")
        if isinstance(previous, str) and previous.startswith("The research update needs "):
            words["detail"] = (
                previous.partition(". ")[0] + ". " + str(words["detail"]).partition(". ")[2]
            )
        body = {
            **{key: value for key, value in body.items() if key != "network_access"},
            **words,
            "next_requests": {
                **{
                    name: request
                    for name, request in (body.get("next_requests") or {}).items()
                    if request.get("operation") != "NETWORK_ACCESS_SET"
                },
                **_onward(code, words)["next_requests"],
            },
        }
    offered = "command" in body or "bring_a_list" in (body.get("next_commands") or {})
    if workspace is not None and code in NEEDS_A_LIST and not offered:
        begins = first_use_command(workspace, "<their exact sentence>", "<date>")
        body = {**body, "command": begins}
    # An owner that words a refusal under `message` (a bundle's, a contract's located fields)
    # has worded it: the envelope shows `detail`, so its words are that.
    said = body.get("message") if isinstance(body.get("message"), str) else None
    if not (words or body.get("detail") or said):
        words = told_by_category(code, workspace=workspace)
    detail = body.get("detail") or said or words.get("detail")
    missing = {
        **({} if body.get("detail") or not detail else {"detail": detail}),
        **(
            {}
            if body.get("next_action") or body.get("next_requests") or not words.get("next_action")
            else {"next_action": words["next_action"]}
        ),
    }
    kept = {"next_commands": words["next_commands"]} if "next_commands" in words else {}
    return {**_onward(code, words), **kept, **body, **missing, **error_projection(body)}


def _refusal_body_problem(body: dict[str, Any], *, label: str) -> str | None:
    """Check a refusal row for words and an actual route or declared manual instruction."""
    code = refusal_code(body) or body.get("status")
    lacks = [] if body.get("detail") else ["words"]
    if decision := body.get("decision_id"):
        for choice in ("approve", "decline"):
            request = (body.get("next_requests") or {}).get(choice) or {}
            confirmation = request.get("person_confirmation") or {}
            if (
                request.get("operation") != "DECISION_ANSWER"
                or request.get("decision_id") != decision
                or request.get("decision_answer") != choice
                or confirmation.get("question") != body.get("detail")
                or "words" not in confirmation
                or confirmation["words"] is not None
            ):
                lacks.append(f"an exact {choice} call for its decision")
    action = body.get("next_action")
    catalog_action = refusal_words(str(code)).get("next_action")
    manual_route = isinstance(action, str) and bool(action) and action == catalog_action
    request_routes = [
        request
        for name, request in offered_requests(body).items()
        if _request_route_problem(request) is None
        or (
            code == "workspace_context.writer_busy"
            and name == "again"
            and request_problem(request) is None
            and not choices(request)
        )
    ]
    field_paths = body.get("fields")
    missing_judgment_fields = (
        code == "strategy_judge.entry_needed"
        and not action
        and not body.get("next_requests")
        and isinstance(field_paths, list)
        and bool(field_paths)
        and all(
            isinstance(path, list) and len(path) == 1 and path[0] in STRATEGY_JUDGE_ENTRY_FIELDS
            for path in field_paths
        )
    )
    no_pending_decision = not body.get("decision_id") and body.get("message_id") in {
        "plugin_activation.declined",
        "plugin_activation.unattended",
    }
    if not (manual_route or request_routes or missing_judgment_fields or no_pending_decision):
        lacks.append(
            "a way on" if not action and not body.get("next_requests") else "a usable way on"
        )
    if not lacks:
        return None
    return f"{label} {code} lacks " + " and ".join(lacks)


def _request_route_problem(request: Mapping[str, Any]) -> str | None:
    """Whether a request is accepted and names the object its command acts on."""
    if problem := request_problem(request):
        return problem
    operation, table = str(request.get("operation")), command_table()
    positional = table["positional"].get(operation)
    if not isinstance(positional, str) or request.get(positional):
        return None
    # A command that takes one of several groups of fields may act on what another group names.
    ways = table["alternatives"].get(operation, ())
    if any(positional not in way and all(map(request.get, way)) for way in ways):
        return None
    return f"{positional} is not named"


def _collection_item_refused(row: Mapping[str, Any]) -> bool:
    """An item is refused only when its own disposition says so.

    Execution failures and unavailable metadata may carry a `failure_code` while the record
    itself was read successfully. A collection item therefore needs an explicit refused status
    or disposition; top-level refusals keep the broader `refused()` semantics.
    """
    return any(
        isinstance(value, str) and (value == "REFUSED" or value.startswith("REFUSED_"))
        for value in (row.get("status"), row.get("disposition"))
    )


def refusal_problem(
    body: dict[str, Any],
    *,
    operation: str | None = None,
    collection_fields: tuple[str, ...] = (),
) -> str | None:
    """What a refusal lacks of OP4, including refused rows in collection answers.

    Args:
        body: The answer as it left the Host.
        operation: The operation whose answer is checked, when available.
        collection_fields: The answer's registered top-level record arrays or maps, supplied by its
            answer owner. This checker does not discover operations or answer-model fields.

    Returns:
        None for an answer without an unheld refusal; else the missing words or usable next step.
    """
    if refused(body):
        if any(
            isinstance(body.get(field), (list, dict)) and body[field] for field in collection_fields
        ):
            return f"{operation} refused the collection while returning item rows"
        return _refusal_body_problem(body, label="refusal")
    if operation is None:
        return None
    for field in collection_fields:
        rows = body.get(field)
        if not isinstance(rows, (list, dict)):
            continue
        items = rows.items() if isinstance(rows, dict) else enumerate(rows)
        for index, row in items:
            if not isinstance(row, dict) or not _collection_item_refused(row):
                continue
            problem = _refusal_body_problem(row, label=f"{operation}.{field}[{index}] refusal")
            if problem:
                return problem
    return None


def outcome_of(body: dict[str, Any]) -> Outcome:
    """The one table from an owner's answer to the CLI's outcome.

    A Task's state counts wherever the answer writes it, ``lifecycle`` or ``status``, over the
    whole lifecycle: work that waits, runs or awaits a decision is pending, and a blocked or
    cancelled Task, or a feature trial stopped on a failed step, is refused. A
    recovery view is the read of a stop, admitted: the stopped Task is its data.

    Args:
        body: The full owner answer.

    Returns:
        The CLI outcome.
    """
    state = task_state(body)
    trial = body.get("state") if body.get("status") == "FEATURE_TRIAL" else None
    stop = state in _REFUSED_STATES and body.get("kind") != "TaskRecoveryView"
    if refused(body) or stop or trial == "STOPPED":
        return "REFUSED"
    disposition = body.get("status", body.get("disposition"))
    if (
        body.get("wait_status")
        or (isinstance(disposition, str) and disposition in _PENDING_DISPOSITIONS)
        or state in _PENDING_STATES
        or trial == "RUNNING"
    ):
        return "PENDING"
    return "OK"


def task_runs(body: dict[str, Any]) -> bool:
    """Whether the Task an answer speaks of is at work, so that only its end brings more: not one
    that was approved and waits for its run."""
    pending = outcome_of(body) == "PENDING" and task_state(body) not in WAIT_EXITS
    unsent = body.get("next_action") == "RESUME_APPROVED_WORK"
    return pending and not unsent and isinstance(body.get("task_id"), str)


_ITS_OWN: Final = frozenset(
    {"STATUS", "CANCEL", "WAKE_REGISTER", "TASK_RECOVERY", "RESEARCH_STRATEGY_CONTROLS"}
)
"""What reads a Task's own state, tells its end or stops it, and the strategy controls, which
their owner offers before that end, once the returns they need stand (`awaited_request`)."""


def while_its_task_runs(answer: dict[str, Any]) -> dict[str, Any]:
    """An answer whose Task is at work, without the offers that need its end: what stays is the
    Task's own (`_ITS_OWN`), its readback, and a run, which joins the work and waits for it."""
    if not task_runs(answer):
        return answer
    task = answer["task_id"]

    def stands(way: Any) -> bool:
        asked = way.get("request", way) if isinstance(way, Mapping) else {}
        operation = str(asked.get("operation"))
        reads_it = operation.endswith("_READBACK") and asked.get("task_id") == task
        return operation in _ITS_OWN or reads_it or operation.endswith("_RUN")

    return {
        part: {name: way for name, way in held.items() if stands(way)}
        if part in ("next_requests", "next_templates") and isinstance(held, Mapping)
        else held
        for part, held in answer.items()
    }


class ClientRefusal(NamedTuple):
    """CLI outcome and recovery guidance for a local client refusal."""

    outcome: Outcome
    next_action: str
    detail: str


_REOPEN = "START_OR_REOPEN_LOCAL_WEB"
_INSPECT = "RECONNECT_AND_INSPECT_SAME_TASK"
RESEND_KEYED: Final = "RESEND_THE_SAME_KEYED_SUBMISSION"
READ_WHAT_IS_DONE: Final = "READ_WHAT_IS_DONE_BEFORE_SENDING_IT_AGAIN"
_FULL = "USE_FULL_RESPONSE_OR_EXACT_SAVED_EXPORT_FOR_THIS_ACTION"
_DRAFT = "EXPORT_FRESH_EXPERIMENT_DRAFT"
_BUNDLE = "CHOOSE_A_NEW_BUNDLE_DIRECTORY"
_DAMAGED = ClientRefusal(
    "REFUSED",
    "RESTORE_ANOTHER_GENERATION",
    "A stored object of this generation no longer matches its digest, so nothing of it "
    "is trusted; restore an earlier generation with --generation.",
)
_ANSWERS_MISSING: Final = ClientRefusal(
    "INVALID_INPUT",
    "GIVE_A_FOLDER_WITH_WRITTEN_ANSWERS",
    "local_client.review_answers_missing",
)
"""`review continue` with no answer to send, the strategy it names after the colon."""


_CLIENT_REFUSALS: Final[tuple[tuple[str, ClientRefusal], ...]] = (
    *(
        (code, ClientRefusal("INVALID_INPUT", **refusal_words(code)))
        for code in (
            "local_client.report_sentence_not_admitted",
            "local_client.report_route_not_admitted",
            # a relayed person question, checked before sending (questions.relayed_question)
            "person_confirmation.question_unknown",
            "person_confirmation.question_mismatch",
        )
    ),
    *(  # each detail is its registered message, worded in the answer's language
        (code, ClientRefusal("INVALID_INPUT", "READ_THE_OFFERED_QUESTION", code))
        for code in (
            "person_confirmation.question_missing",
            "person_confirmation.question_words_differ",
            "person_confirmation.analyst_offer_changed",
        )
    ),
    (
        "person_confirmation.",
        ClientRefusal(
            "INVALID_INPUT", "READ_THE_OFFERED_QUESTION", "person_confirmation.relay_refused"
        ),
    ),
    # First match wins: an exact code before the prefix that also covers it.
    (
        "local_client.saved_answer_invalid",
        ClientRefusal(
            "INVALID_INPUT",
            "READ_A_FULL_SAVED_OWNER_ANSWER",
            "This file is not a full saved owner answer in JSON or safe YAML. Read the file "
            "the original command saved with --output; its owner fields are at the root, "
            "not inside a printed CLI envelope. No Host request was sent.",
        ),
    ),
    (
        "local_client.saved_answer_incomplete",
        ClientRefusal(
            "INVALID_INPUT",
            "READ_A_FULL_SAVED_OWNER_ANSWER",
            "This file holds a compact or incomplete display. Read the full owner answer "
            "the original command saved with --output; a compact display cannot supply "
            "missing values or whole references. No Host request was sent.",
        ),
    ),
    (
        "local_client.saved_answer_format_unavailable:",
        ClientRefusal(
            "INVALID_INPUT",
            "READ_A_FULL_SAVED_OWNER_ANSWER",
            "This saved display format cannot be read as a full owner answer. Use the JSON "
            "or YAML file the original command saved with --output. An HTML report is a "
            "display, not that answer. No Host request was sent.",
        ),
    ),
    (
        "local_client.saved_answer_section_unknown:",
        ClientRefusal(
            "INVALID_INPUT",
            "READ_THE_LISTED_SAVED_SECTIONS",
            "local_client.saved_answer_section_unknown",
        ),
    ),
    (
        "activity.cursor_invalid",
        ClientRefusal("INVALID_INPUT", **refusal_words("activity.cursor_invalid")),
    ),
    (
        "activity.observation_id_invalid",
        ClientRefusal(
            "INVALID_INPUT",
            "READ_ACTIVITY_THEN_USE_ITS_COMPLETE_OBSERVATION_ID",
            "activity.observation_id_invalid",
        ),
    ),
    (
        "activity.query_selection_conflict",
        ClientRefusal("INVALID_INPUT", **refusal_words("activity.query_selection_conflict")),
    ),
    # `backup restore` is the client's own, with no Host: its refusals too.
    (
        "local_client.restore_unavailable",
        ClientRefusal(
            "REFUSED",
            "RUN_THE_INSTALLED_ENTRY",
            "local_client.restore_unavailable",
        ),
    ),
    (
        "workspace_backup.workspace_id_",
        ClientRefusal(
            "INVALID_INPUT",
            "NAME_THE_WORKSPACE_ID",
            "A workspace's backups are found by its identity: its manifest cannot be read, "
            "so name it with --workspace-id, as a directory name.",
        ),
    ),
    # A workspace plugin's template and checks: each refusal says the way on (OP12).
    (
        "local_client.plugin_unavailable",
        ClientRefusal(
            "REFUSED",
            "RUN_THE_INSTALLED_ENTRY",
            "local_client.plugin_unavailable",
        ),
    ),
    (
        "plugin_new.exists:",
        ClientRefusal(
            "INVALID_INPUT",
            "NAME_ANOTHER_PLUGIN_OR_EDIT_ITS_FILES",
            "plugin_new.exists",
        ),
    ),
    (
        "plugin_new.name_invalid:",
        ClientRefusal(
            "INVALID_INPUT",
            "NAME_THE_PLUGIN_AGAIN",
            "plugin_new.name_invalid",
        ),
    ),
    (
        "plugin_new.outside_workspace:",
        ClientRefusal(
            "REFUSED",
            "REPLACE_THE_LINKED_PLUGINS_FOLDER",
            "plugin_new.outside_workspace",
        ),
    ),
    (
        "plugin_new.workspace_absent",
        ClientRefusal("REFUSED", "SERVE_A_RESEARCH_WORKSPACE", "plugin.workspace_absent"),
    ),
    (
        "plugin_verify.workspace_absent",
        ClientRefusal("REFUSED", "SERVE_A_RESEARCH_WORKSPACE", "plugin.workspace_absent"),
    ),
    *(
        (
            code,
            ClientRefusal(
                "REFUSED", "CHANGE_THE_PLUGIN_THEN_RUN_IT_AGAIN", "task_control.source_refused"
            ),
        )
        for code in ("task_control.source_", "plugin_library.", "plugin_record.")
    ),
    (
        "plugin_verify.",
        ClientRefusal(
            "REFUSED",
            "CHANGE_THE_PLUGIN_THEN_VERIFY_AGAIN",
            "plugin_verify.check_failed",
        ),
    ),
    # A strategy's file and its check, the same way.
    (
        "strategy_new.exists:",
        ClientRefusal(
            "INVALID_INPUT", "NAME_ANOTHER_STRATEGY_OR_EDIT_ITS_FILE", "strategy_new.exists"
        ),
    ),
    (
        "strategy_new.name_invalid:",
        ClientRefusal("INVALID_INPUT", "NAME_THE_STRATEGY_AGAIN", "strategy_new.name_invalid"),
    ),
    (
        "strategy_new.start_unknown:",
        ClientRefusal(
            "INVALID_INPUT", "NAME_A_STRATEGY_TO_START_FROM", "strategy_new.start_unknown"
        ),
    ),
    (
        "strategy_new.outside_workspace:",
        ClientRefusal(
            "REFUSED", "REPLACE_THE_LINKED_STRATEGIES_FOLDER", "strategy_new.outside_workspace"
        ),
    ),
    (
        "strategy_new.workspace_absent",
        ClientRefusal("REFUSED", "SERVE_A_RESEARCH_WORKSPACE", "strategy.workspace_absent"),
    ),
    *(
        (
            prefix,
            ClientRefusal("REFUSED", "CHANGE_THE_FILE_THEN_CHECK_AGAIN", "strategy_check.failed"),
        )
        for prefix in ("strategy_check.", "strategy_file.", "task_control.strategy_")
    ),
    # A model's file and its check, the same way.
    (
        "model_new.exists:",
        ClientRefusal("INVALID_INPUT", "NAME_ANOTHER_MODEL_OR_EDIT_ITS_FILE", "model_new.exists"),
    ),
    (
        "model_new.name_taken:",
        ClientRefusal("INVALID_INPUT", "NAME_ANOTHER_MODEL", "model_new.name_taken"),
    ),
    (
        "model_new.name_invalid:",
        ClientRefusal("INVALID_INPUT", "NAME_THE_MODEL_AGAIN", "model_new.name_invalid"),
    ),
    (
        "model_new.outside_workspace:",
        ClientRefusal("REFUSED", "REPLACE_THE_LINKED_MODELS_FOLDER", "model_new.outside_workspace"),
    ),
    (
        "model_new.workspace_absent",
        ClientRefusal("REFUSED", "SERVE_A_RESEARCH_WORKSPACE", "model.workspace_absent"),
    ),
    # A model's scaffold and contract (EX): each refusal says the way on (OP12).
    (
        "local_client.sandbox_unavailable",
        ClientRefusal(
            "REFUSED",
            "RUN_THE_INSTALLED_ENTRY",
            "local_client.sandbox_unavailable",
        ),
    ),
    (
        "model_sandbox.host_serving",
        ClientRefusal(
            "REFUSED",
            "STOP_THE_HOST_THEN_SANDBOX",
            "A sandbox copies the workspace at rest: stop the Host that serves it (`host stop`), "
            "run the sandbox, and start the Host again.",
        ),
    ),
    (
        "model_sandbox.no_alpha_study",
        ClientRefusal(
            "INVALID_INPUT",
            "GIVE_AN_ALPHA_STUDY_WITH_--file",
            "model_sandbox.no_alpha_study",
        ),
    ),
    (
        "model_sandbox.study_names_no_model",
        ClientRefusal(
            "INVALID_INPUT",
            "GIVE_AN_ALPHA_MODEL_STUDY_WITH_--file",
            "The study names no model to put this one in place of (a lifecycle study declares "
            "a component's recipe); give an Alpha model-development study with --file, or none "
            "for the latest published one.",
        ),
    ),
    (
        "model_sandbox.",
        ClientRefusal(
            "REFUSED",
            "READ_THE_STUDY_OR_THE_COPY_AND_SANDBOX_AGAIN",
            "The sandbox's study or its copy refused, as the code names; `--keep` keeps the "
            "copy to read.",
        ),
    ),
    (
        "model_extension.editable_checkout_required",
        ClientRefusal(
            "REFUSED",
            "AUTHOR_THE_MODEL_IN_AN_EDITABLE_CHECKOUT",
            "model_extension.editable_checkout_required",
        ),
    ),
    (
        "model_extension.library_outside_lock:",
        ClientRefusal(
            "REFUSED",
            "ASK_A_PERSON_TO_APPROVE_THE_DEPENDENCY",
            "A library outside the locked environment is a new dependency: a person approves "
            "it first, and nothing is written until the lock holds it.",
        ),
    ),
    (
        "model_extension.entry_exists:",
        ClientRefusal(
            "INVALID_INPUT",
            "NAME_ANOTHER_MODEL_OR_EDIT_ITS_FILES",
            "A model of this id is installed or already scaffolded: give the declaration "
            "another model_id, or edit the files already written.",
        ),
    ),
    (
        "model_extension.not_found:",
        ClientRefusal(
            "INVALID_INPUT",
            "SCAFFOLD_THE_MODEL_FIRST",
            "model_extension.not_found",
        ),
    ),
    (
        "model_declaration.",
        ClientRefusal(
            "INVALID_INPUT",
            "CORRECT_THE_DECLARATION",
            "model_declaration.correct_fields",
        ),
    ),
    (
        "search_axes.",
        ClientRefusal(
            "INVALID_INPUT",
            "CORRECT_THE_DECLARATION",
            "The declaration's axes are malformed; the code names the axis to correct.",
        ),
    ),
    (
        "model_extension.",
        ClientRefusal(
            "REFUSED",
            "CORRECT_THE_MODEL_AND_CHECK_AGAIN",
            "model_extension.check_failure",
        ),
    ),
    (
        "model_contract.",
        ClientRefusal(
            "REFUSED",
            "CORRECT_THE_MODEL_AND_CHECK_AGAIN",
            "model_contract.check_failure",
        ),
    ),
    (
        "workspace_backup.restore_target_",
        ClientRefusal(
            "INVALID_INPUT",
            "CHOOSE_A_NEW_RESTORE_DIRECTORY",
            "A restore writes onto a new or empty directory, outside the backup root and "
            "the workspace; name another --dir.",
        ),
    ),
    (
        "workspace_backup.generation_not_found",
        ClientRefusal(
            "INVALID_INPUT",
            "NAME_A_KEPT_GENERATION",
            "No generation kept for this workspace directory has a hash beginning so, or none "
            "is kept there; `backup list` lists the kept generations, and a restore takes a "
            "hash as it shows it.",
        ),
    ),
    (
        "workspace_backup.generation_ambiguous",
        ClientRefusal(
            "INVALID_INPUT",
            "GIVE_MORE_OF_THE_GENERATION_HASH",
            "Two or more kept generations begin with that value; give more of the hash, as "
            "`backup list --view full` shows it whole.",
        ),
    ),
    (
        "workspace_backup.root_inside_workspace",
        ClientRefusal(
            "INVALID_INPUT",
            "NAME_A_BACKUP_ROOT_OUTSIDE_THE_WORKSPACE",
            "A backup root inside the workspace would be lost with it; name one outside "
            "with --root.",
        ),
    ),
    ("workspace_backup.object_invalid", _DAMAGED),
    ("workspace_backup.table_not_held", _DAMAGED),
    (
        "local_client.service_not_running",
        ClientRefusal(
            "NO_HOST",
            _REOPEN,
            "No Host serves this workspace, so nothing was sent. Start one with "
            "`serve --no-browser --detach`, which returns once it serves, or open the Local Web.",
        ),
    ),
    (
        "local_client.connection_lost_task_may_still_run",
        ClientRefusal(
            "NO_HOST",
            _INSPECT,
            "The connection to the Host was lost while the request was in flight, so whether "
            "it ran is unknown. Inspect the same Task before sending work again.",
        ),
    ),
    (
        "spawn.tree_memory_limit",
        ClientRefusal(
            "NO_HOST",
            _INSPECT,
            "spawn.tree_memory_limit.delivery",
        ),
    ),
    (
        "spawn.host_aborted",
        ClientRefusal(
            "NO_HOST",
            _INSPECT,
            "spawn.host_aborted.delivery",
        ),
    ),
    (
        "local_client.connection_lost_read",
        ClientRefusal(
            "NO_HOST",
            "SEND_THE_SAME_READ_AGAIN",
            "The connection to the Host was lost while this read was in flight. A read changes "
            "nothing, so send the same request again, which this answer offers.",
        ),
    ),
    (
        ROAD_WAIT_EXPIRED,
        ClientRefusal("PENDING", "SEND_THE_SAME_REQUEST_AGAIN", ROAD_WAIT_EXPIRED),
    ),
    (
        "local_client.flow_deadline",
        ClientRefusal("REFUSED", _INSPECT, "local_client.flow_deadline"),
    ),
    (
        "data_layer.host_running",
        ClientRefusal(
            "REFUSED",
            "USE_THE_SERVING_HOST_OR_NAME_A_FRESH_DATA_ROOT",
            "host.contact.occupied",
        ),
    ),
    (
        CONTACT_TIMEOUT,
        ClientRefusal("NO_ANSWER", "SEND_THE_SAME_REQUEST_AGAIN", CONTACT_TIMEOUT),
    ),
    (
        "local_client.host_handover_pending",
        ClientRefusal(
            "REFUSED",
            "RETRY_AFTER_THE_HOST_RELEASES_THE_ROOT",
            "host.contact.handover_pending",
        ),
    ),
    (
        "local_client.codex_loopback_denied",
        ClientRefusal(
            "REFUSED",
            "ASK_FOR_CODEX_NETWORK_ACCESS",
            "host.contact.codex_loopback_denied",
        ),
    ),
    (
        "local_client.connection_not_local",
        ClientRefusal(
            "REFUSED",
            _REOPEN,
            "host.contact.nonlocal",
        ),
    ),
    (
        "local_client.connection_unreadable",
        ClientRefusal(
            "NO_HOST",
            _REOPEN,
            "This workspace's connection record cannot be read; starting its Host writes it.",
        ),
    ),
    (
        "local_client.workspace_mismatch",
        ClientRefusal(
            "NO_HOST",
            _REOPEN,
            "The connection record names another workspace, so no Host serves this one.",
        ),
    ),
    (
        "local_client.connection_path_escapes_workspace",
        ClientRefusal(
            "REFUSED",
            _REOPEN,
            "local_client.connection_path_escapes_workspace",
        ),
    ),
    (
        "local_client.connection_owner_mismatch",
        ClientRefusal(
            "NO_HOST",
            "STOP_THE_HOST_THAT_WROTE_IT",
            "local_client.connection_owner_mismatch",
        ),
    ),
    (
        "local_client.http_refused:",
        ClientRefusal(
            "REFUSED",
            _INSPECT,
            "The Host answered with the HTTP status after the colon and no owner's answer, so "
            "whether the request ran is unknown. Inspect the same Task before sending work again.",
        ),
    ),
    (
        "local_client.compact_reference_requires_full_response:",
        ClientRefusal(
            "INVALID_INPUT",
            _FULL,
            "The compact view left out the part named after the colon, which this continues "
            "from: continue from a full response (--view full) or the exact --output file.",
        ),
    ),
    (
        "local_client.operation_document_has_no_next_request",
        ClientRefusal(
            "INVALID_INPUT",
            "USE_REQUEST_FILE_FOR_OPERATIONS_OR_RESPONSE_FROM_WITH_ACTION",
            "local_client.operation_document_has_no_next_request",
        ),
    ),
    (
        "local_client.operation_has_no_editable_declaration:",
        ClientRefusal(
            "INVALID_INPUT",
            "SAVE_THE_DECLARATION_FROM_ITS_AUTHORING_READ",
            "The selected operation named after the colon reads execution results, not an "
            "editable declaration; use study export or the retained study preview, or feature "
            "controls or the Feature catalog readback, to save its declaration.",
        ),
    ),
    (
        "local_client.operation_has_no_declaration_file:",
        ClientRefusal(
            "INVALID_INPUT",
            "GIVE_OPEN_REQUEST_FIELDS_WITH_CHOICES",
            "The selected operation named after the colon takes no declaration file; "
            "keep --from and --action, and give its open request fields with --choices.",
        ),
    ),
    (
        "local_client.request_file_or_selected_response_required",
        ClientRefusal(
            "INVALID_INPUT",
            "USE_REQUEST_FILE_FOR_OPERATIONS_OR_RESPONSE_FROM_WITH_ACTION",
            "local_client.request_file_or_selected_response_required",
        ),
    ),
    (
        # Before the broad prefix below, which matched it first.
        "local_client.next_request_needs_choice:",
        ClientRefusal(
            "INVALID_INPUT",
            "GIVE_THE_CHOICE_WITH_THE_SAME_ACTION",
            "local_client.next_request_needs_choice",
        ),
    ),
    (
        "local_client.next_request_",
        ClientRefusal(
            "INVALID_INPUT",
            "CHOOSE_ONE_OFFERED_NEXT_REQUEST",
            "The answer offers next requests, and the command names none of them it can "
            "send; the ones offered follow the code.",
        ),
    ),
    (
        "local_client.response_reference_",
        ClientRefusal(
            "INVALID_INPUT",
            _FULL,
            "The --from file does not hold the reference this command needs; continue from "
            "the full answer that named it.",
        ),
    ),
    (
        "local_client.bound_reference_override:",
        ClientRefusal(
            "INVALID_INPUT",
            "OMIT_THE_FLAG_THE_RESPONSE_ALREADY_BINDS",
            "The --from answer already binds this field, and a flag does not change it.",
        ),
    ),
    (
        "local_client.answer_names_two_books",
        ClientRefusal(
            "INVALID_INPUT",
            "CONTINUE_FROM_THE_BOOKS_OWN_ANSWER",
            "local_client.answer_names_two_books",
        ),
    ),
    (
        "local_client.alpha_comparison_reopen_unavailable",
        ClientRefusal(
            "REFUSED",
            "OPEN_THE_ALPHA_PAGE",
            "The comparison's answer does not name both studies and both candidates, so no "
            "link reopens it; the answer stands as returned, and the Alpha page chooses the pair.",
        ),
    ),
    (
        "local_client.plan_file_or_draft_document_required",
        ClientRefusal(
            "INVALID_INPUT",
            _DRAFT,
            "A plan is made from a draft (--from) or a plan file.",
        ),
    ),
    (
        "local_client.document_empty",
        ClientRefusal(
            "INVALID_INPUT",
            "WRITE_THE_DOCUMENT_INTO_THE_FILE",
            "The file is empty: nothing was written into it. Write the answer's JSON or the "
            "request's YAML into it, then send it again.",
        ),
    ),
    (
        "local_client.document_missing",
        ClientRefusal(
            "INVALID_INPUT",
            "CHECK_THE_FILE_PATH",
            "No file is at the path `document_location.file` names: send the path an answer "
            "named or your own --output wrote, as written (a relative path resolves from the "
            "shell's directory), then send it again.",
        ),
    ),
    (
        "local_client.field_given_twice:",
        ClientRefusal(
            "INVALID_INPUT",
            "GIVE_EACH_FIELD_ONCE",
            "A field was given twice, by a flag, --file or --choices (the code names it): give "
            "each field once; --choices only fills what the saved answer's request leaves open.",
        ),
    ),
    (
        "local_client.document_too_large",
        ClientRefusal(
            "INVALID_INPUT",
            "SEND_A_SMALLER_DOCUMENT",
            "The document is larger than one request carries: `document_size` gives its bytes "
            "and the bound. Cite exact reads by their requests (a goal submission's "
            "`references`) instead of pasting whole answers into it, then send it again.",
        ),
    ),
    (
        # A document's own syntax, named at the line and column where reading stopped (AX15).
        "local_client.document_unreadable",
        ClientRefusal(
            "INVALID_INPUT",
            "CORRECT_THE_DOCUMENT_WHERE_READING_STOPPED",
            "local_client.document_unreadable",
        ),
    ),
    (
        "local_client.document_",
        ClientRefusal(
            "INVALID_INPUT",
            "CHECK_INPUT_DOCUMENT_AND_SCHEMA",
            "local_client.document_shape",
        ),
    ),
    (
        "local_client.operation_unknown",
        ClientRefusal(
            "INVALID_INPUT",
            "READ_CAPABILITIES",
            "local_client.operation_unknown",
        ),
    ),
    (
        "local_client.request_invalid",
        ClientRefusal(
            "INVALID_INPUT",
            "READ_CAPABILITIES_SCHEMA",
            "local_client.request_invalid",
        ),
    ),
    (
        "local_client.boolean_invalid",
        ClientRefusal(
            "INVALID_INPUT",
            "WRITE_TRUE_OR_FALSE",
            "A yes-or-no field takes true or false, and nothing else.",
        ),
    ),
    (
        "local_client.declaration_unavailable",
        ClientRefusal(
            "REFUSED",
            "SAVE_THE_DECLARATION_FROM_CONTROLS_OR_A_DRAFT",
            "This answer carries no editable declaration; `study controls`, `study "
            "draft` and `feature controls` answer with one, and --output saves this answer whole.",
        ),
    ),
    (
        "local_client.section_unknown:",
        ClientRefusal(
            "INVALID_INPUT",
            "ASK_FOR_A_PART_THE_ANSWER_HAS",
            "local_client.section_unknown",
        ),
    ),
    (
        "local_client.usage_invalid",
        ClientRefusal(
            "INVALID_INPUT",
            "READ_HELP",
            "The command line does not parse; `--help` after the verb shows its arguments.",
        ),
    ),
    (
        "local_client.workspace_absent",
        ClientRefusal("REFUSED", "USE_THE_INTENDED_WORKSPACE", "local_client.workspace_absent"),
    ),
    # A workspace left out is the session's binding's, or refused in words.
    (
        "local_client.workspace_unbound",
        ClientRefusal(
            "INVALID_INPUT",
            "NAME_THE_WORKSPACE_OR_BIND_THIS_SESSION",
            "local_client.workspace_unbound",
        ),
    ),
    (
        "local_client.workspace_binding_unverified:",
        ClientRefusal(
            "INVALID_INPUT",
            "NAME_THE_WORKSPACE",
            "local_client.workspace_binding_unverified",
        ),
    ),
    (
        "local_client.workspace_bound_to_another_session",
        ClientRefusal(
            "INVALID_INPUT",
            "NAME_THE_WORKSPACE",
            "local_client.workspace_bound_to_another_session",
        ),
    ),
    (
        "local_client.session_unnamed",
        ClientRefusal(
            "INVALID_INPUT",
            "BIND_FROM_INSIDE_THE_AGENT_SESSION",
            "local_client.session_unnamed",
        ),
    ),
    (
        "local_client.session_bind_refused:",
        ClientRefusal(
            "REFUSED",
            "RESOLVE_THE_NAMED_CAUSE_THEN_BIND",
            "The binding was refused for the reason its code names after the colon, and nothing "
            "was written: `native_bridge.project_declaration_missing`, no folder up from here "
            "holds this host's AlphaLattice project declaration (configure the project, then "
            "bind); `native_bridge.existing_configuration_differs`, this exact host/Session "
            "already has another workspace or usage scope: run `alphalattice session unbind` "
            "inside this Session, then bind again. A new Session binds independently; "
            "`native_bridge.workspace_missing`, the workspace named is not a folder; "
            "`native_bridge.files_unavailable`, a path other than the project's binding cannot be "
            "written (a project binding the sandbox denies is kept in the workspace instead).",
        ),
    ),
    (
        "local_client.session_unbind_refused:",
        ClientRefusal(
            "REFUSED",
            "RESOLVE_THE_NAMED_CAUSE_THEN_UNBIND",
            "local_client.session_unbind_refused",
        ),
    ),
    (
        "local_client.output_write_refused",
        ClientRefusal(
            "REFUSED",
            "USE_STDOUT_OR_A_WRITABLE_UNUSED_OUTPUT_PATH",
            "The answer could not be written to --output; it is printed here instead.",
        ),
    ),
    (
        "local_client.page_write_refused",
        ClientRefusal("REFUSED", "EXPORT_THE_REPORT_AGAIN", "local_client.page_write_refused"),
    ),
    (
        "local_client.output_format_unavailable:",
        ClientRefusal(
            "REFUSED",
            "USE_JSON_OR_A_FORMAT_PROVIDED_BY_THIS_OPERATION",
            "This answer has no such format; json and yaml always exist, html for a report.",
        ),
    ),
    (
        "local_client.dated_position_requires_json",
        ClientRefusal(
            "INVALID_INPUT",
            "USE_REPORT_SESSION_WITH_JSON_OR_EXPORT_THE_UNCHANGED_WHOLE_HTML_REPORT",
            "A dated position reads only as JSON; the HTML report is exported whole.",
        ),
    ),
    (
        "local_client.output_exists_choose_another_path",
        ClientRefusal(
            "INVALID_INPUT",
            "CHOOSE_UNUSED_OUTPUT_PATH",
            "local_client.output_exists_choose_another_path",
        ),
    ),
    (
        "local_client.output_",
        ClientRefusal(
            "INVALID_INPUT",
            "CHOOSE_UNUSED_OUTPUT_PATH",
            "local_client.output_path_unusable",
        ),
    ),
    ("local_client.review_answers_missing", _ANSWERS_MISSING),
    ("local_client.review_answers_missing:", _ANSWERS_MISSING),
    (
        "local_client.cro_directory_required",
        ClientRefusal(
            "INVALID_INPUT",
            "GIVE_A_NEW_CRO_FOLDER",
            "The Analysts' answers are accepted and the CRO's bundle is offered; name a new "
            "or empty folder for it with --cro-dir and run the command again.",
        ),
    ),
    (
        "local_client.bundle_directory_exists",
        ClientRefusal(
            "INVALID_INPUT",
            _BUNDLE,
            "The directory contains unrelated or changed output. Choose a new or empty "
            "directory, or continue this review's matching output. Existing files are kept.",
        ),
    ),
    (
        "local_client.bundle_",
        ClientRefusal(
            "REFUSED",
            _BUNDLE,
            "The bundle could not be written from the Host's answer.",
        ),
    ),
    (
        "local_client.continuation_bundle_",
        ClientRefusal(
            "INVALID_INPUT",
            _DRAFT,
            "The continuation bundle is not a current draft; export a fresh one.",
        ),
    ),
    (
        "local_client.plan_source_unsupported:",
        ClientRefusal(
            "INVALID_INPUT",
            "PLAN_FROM_CONTROLS_A_DRAFT_OR_A_PREVIEW",
            "local_client.plan_source_unsupported",
        ),
    ),
    (
        "local_client.request_timeout_outside_0_600",
        ClientRefusal(
            "INVALID_INPUT",
            "SET_REQUEST_TIMEOUT_BETWEEN_0_AND_600_SECONDS",
            "--request-timeout is seconds of HTTP waiting, above 0 and at most 600.",
        ),
    ),
    (
        "local_client.next_from_invalid",
        ClientRefusal(
            "INVALID_INPUT",
            "GIVE_--next-from_WITH_--list-next",
            "--next-from N pages the listing --list-next prints, from its Nth entry (0 or "
            "more); give both, or neither.",
        ),
    ),
    (
        "local_client.max_wait_invalid",
        ClientRefusal(
            "INVALID_INPUT",
            "SET_MAX_WAIT_ABOVE_0_SECONDS_OR_OMIT_IT",
            "cli.max_wait_invalid",
        ),
    ),
    (
        "local_client.each_stage_needs_task",
        ClientRefusal(
            "INVALID_INPUT",
            "GIVE_--each-stage_WITH_--task",
            "--each-stage returns as one Task verifies each stage; name the Task with --task.",
        ),
    ),
    (
        "local_client.wait_subject_required",
        ClientRefusal(
            "INVALID_INPUT",
            "NAME_ONE_TASK_OR_ONE_GOAL",
            "`activity wait` follows one --task or one --goal.",
        ),
    ),
    (
        "local_client.codex_queue_unavailable",
        ClientRefusal(
            "INVALID_INPUT",
            refusal_words("local_client.codex_queue_unavailable")["next_action"],
            refusal_words("local_client.codex_queue_unavailable")["detail"],
        ),
    ),
    (
        "local_client.each_stage_never_wakes",
        ClientRefusal(
            "INVALID_INPUT",
            "FOLLOW_EACH_STAGE_IN_THE_TURN",
            "A Codex wake comes once, when the Task ends, needs a decision or is deferred; "
            "--each-stage never wakes. Follow each stage inside the turn.",
        ),
    ),
    (
        "local_client.first_use_date_invalid",
        ClientRefusal(
            "INVALID_INPUT",
            "SEND_THE_DATE_AS_YYYY_MM_DD",
            "The date is not a calendar date written YYYY-MM-DD, so nothing was opened. Send "
            "the date the person named in that form.",
        ),
    ),
    (
        "local_client.first_use_date_outside_calendar",
        ClientRefusal(
            "INVALID_INPUT",
            "ASK_FOR_A_DATE_THE_CALENDARS_PLAN",
            "The exchange calendars plan no session on or after this date, so its positions "
            "have no entry session and nothing was opened. Ask the person for a date the "
            "calendars plan.",
        ),
    ),
    (
        "local_client.first_use_setup_missing",
        ClientRefusal(
            "REFUSED",
            "RUN_THE_SETUP_COMMANDS_THEN_THIS_AGAIN",
            "first_use.setup_missing.checkout",  # release folders use `refusal_words`
        ),
    ),
    (
        "local_client.first_use_completed",
        ClientRefusal(
            "REFUSED",
            "GO_ON_IN_THE_NAMED_WORKSPACE",
            "first_use.completed.go_on",
        ),
    ),
    (
        "local_client.codex_notify_needs_task",
        ClientRefusal(
            "INVALID_INPUT",
            "REGISTER_THE_GOALS_CURRENT_TASK",
            "A Codex wake follows one Task, never a goal: register the goal's unfinished Task "
            "this answer offers; a goal wait stays inside the turn.",
        ),
    ),
    (
        "local_client.response_not_",
        ClientRefusal(
            "REFUSED",
            _INSPECT,
            "The Host's answer is not one this client can read, so the outcome is unknown. "
            "Inspect the same Task before sending work again.",
        ),
    ),
)
_OTHER = ClientRefusal(
    "REFUSED",
    _INSPECT,
    "The request was refused before an owner answered; inspect the same Task before sending "
    "work again.",
)


def task_exit_words(task: object, lifecycle: str) -> str:
    """Name the review Task separately from the successful answer submission."""
    return f"The review's Task {task} is {lifecycle}; your submission exits OK (exit 0). "


def client_refusal(code: str) -> ClientRefusal:
    """The outcome, next action and words of a refusal the client raised itself."""
    if code in {
        "local_client.workspace_context_mismatch",
        "local_client.bundle_workspace_invalid",
        "local_client.short_reference_ambiguous",
        "local_client.short_reference_unknown",
    }:
        words = runtime_json(REFUSAL_WORDS_RESOURCE)[code]
        return ClientRefusal("INVALID_INPUT", words["next_action"], words["detail"])
    if code == "agent_bundle.answer_settled":
        return ClientRefusal(
            "REFUSED",
            "RETURN_THE_RECEIPT_TO_YOUR_LEAD",
            "The Host already received this answer from another copy of the workspace. "
            "Return the first submission's receipt to your lead.",
        )
    if code in {
        "agent_bundle.not_prepared",
        "example.port_taken",
        "example.unreadable",
        "script.file_unreadable",
        "workspace_backup.generation_before_blake3",
        "market_data_ops.backup_prices_newer",
        "data_layer.carried_version_conflict",
        "data_layer.backup_record_newer",
        "data_layer.backup_record_conflict",
        "tryout.first_use_workspace",
        "tryout.not_first_use",
        "strategy_check.one_file",
        "table.file_missing",
    }:
        words = refusal_words(code)
        return ClientRefusal("REFUSED", words["next_action"], words["detail"])
    if code in {HOST_RESIDENT_INVALID, "observation.question_scope_invalid"}:
        words = refusal_words(code)
        return ClientRefusal("INVALID_INPUT", words["next_action"], words["detail"])
    if code == "local_client.output_exists_choose_another_path" and _RETRY.get() != "runnable":
        # Words only what the retry backs: a command without its stdin, or no command at all.
        detail = "read.summary_output_for_stdin" if _RETRY.get() == "stdin" else None
        family = client_refusal("local_client.output_")
        return family if detail is None else family._replace(detail=detail)
    for prefix, refusal in _CLIENT_REFUSALS:
        # A prefix ends in `_`, `:` or `.`: a code's family, a code's subjects, an owner's codes.
        if code == prefix or (prefix.endswith(("_", ":", ".")) and code.startswith(prefix)):
            words = catalog_words().get(refusal.detail)
            return refusal._replace(detail=words["en"]) if words else refusal
    return _OTHER


def refusal_told(code: str) -> dict[str, Any]:
    """What an agent is told by a refusal of this code, with what stands after its colon: the words,
    the next action and the requests that go on, by the owner of the refusal itself, the Host's
    (`worded_refusal`) or the command line's own (`client_failure`), else its category's
    (`told_by_category`); empty for what is no code of ours."""
    base = code.partition(":")[0]
    told: dict[str, Any]
    if words := refusal_words(code):
        told = words | _onward(code, words)
    else:  # some are named with a subject alone
        own = [one for one in (code, base, f"{base}:") if client_refusal(one) is not _OTHER]
        if own:
            refusal, known = client_failure(own[0], {}, None, 0, answered=False)
            told = {**known, "detail": refusal.detail, "next_action": refusal.next_action}
        elif "category" not in runtime_json("config/registries/refusals.json")["entries"].get(
            base, {}
        ):
            return {}
        else:
            told = told_by_category(code)
    asks = {way: request for way, request in (told.get("next_requests") or {}).items() if request}
    says = ("detail", "next_action", "next_commands")
    kept: dict[str, Any] = {key: told[key] for key in says if key in told}
    return {**kept, **({"next_requests": asks} if asks else {})}


def refusal_says(code: str) -> str | None:
    """The words alone of `refusal_told`; None where it has none."""
    return refusal_told(code).get("detail")


type Effect = Literal["reads", "adds", "changes"]
"""What a command leaves behind: nothing; a note of its own on this machine that replaces nothing (a
kept forecast, a kept table); or anything more."""

READ_OPERATIONS: frozenset[str] = frozenset(
    {
        # reads: written from each command's effect
        "ACTIVITY_LIST",
        "ACTIVITY_RECENT",
        "ACTIVITY_REFUSALS",
        "ANALYST_READS",
        "ANALYZE_COMPARE",
        "ANALYZE_FORETELL",
        "ANALYZE_GAP",
        "ANALYZE_LOOK",
        "ANALYZE_RELATE",
        "ANALYZE_TABLE",
        "BOOK_RISK",
        "COMMITTEE_READ",
        "COMPARE",
        "CONTROLS",
        "CPU_BUDGET_SHOW",
        "CRO_REVIEW_DOSSIER",
        "CRO_REVIEW_FINDING",
        "DATA_ASK",
        "DATA_ISSUES",
        "DATA_SHOW",
        "DATA_UPDATE_READBACK",
        "DIRECTION_LIST",
        "EVIDENCE_CONSENT",
        "EVIDENCE_CRO",
        "EVIDENCE_CRO_EXPORT",
        "EVIDENCE_DOCUMENTS",
        "EVIDENCE_LEDGER",
        "EVIDENCE_PACKET",
        "EXPERIENCE_BRIEF",
        "EXPERIENCE_CLASS",
        "EXPERIENCE_READ",
        "EXPERIENCE_RECALL",
        "EXPERIENCE_RESEARCH",
        "EXPERIENCE_SQL",
        "EXPERIMENTS",
        "EXPERIMENT_ALPHA_COMPARE",
        "EXPERIMENT_COMPARE",
        "EXPERIMENT_CONTROLS",
        "EXPERIMENT_CURATION",
        "EXPERIMENT_DECLARATION_CONVERT",
        "EXPERIMENT_DELIVERY_EXPORT",
        "EXPERIMENT_DRAFT",
        "EXPERIMENT_EXPORT",
        "EXPERIMENT_FOUNDATIONS",
        "EXPERIMENT_FOUNDATION_DRAFT",
        "EXPERIMENT_FOUNDATION_EXPORT",
        "EXPERIMENT_FOUNDATION_READBACK",
        "EXPERIMENT_FOUNDATION_SUMMARY",
        "EXPERIMENT_PORTFOLIO_DRAFT",
        "EXPERIMENT_PREVIEW_READBACK",
        "EXPERIMENT_READBACK",
        "EXPERIMENT_REPLAY",
        "EXPERIMENT_RISK_EXPORT",
        "EXPERIMENT_RISK_LINKS",
        "EXPERIMENT_SUMMARY",
        "EXPORT",
        "FEATURE_CATALOG_BUILD_READBACK",
        "FEATURE_CATALOG_CONTROLS",
        "FEATURE_CATALOG_READBACK",
        "FEATURE_EXTENSIONS",
        "FEATURE_REVIEW",
        "FEATURE_TRIALS",
        "FEATURE_TRIAL_READBACK",
        "FINALIZATION",
        "GOAL_CONTINUE",
        "GOAL_EXPORT",
        "GOAL_LIST",
        "GOAL_NARRATIVE",
        "GOAL_PROFILE",
        "GOAL_REFERENCE",
        "GOAL_SCHEMA",
        "GOAL_SHOW",
        "MODEL_EXTENSIONS",
        "MODEL_TRAINING_INPUT_READBACK",
        "NETWORK_ACCESS",
        "OPERATION_LIST",
        "PENDING_DECISIONS",
        "PLUGIN_LIST",
        "PORTFOLIO_READBACK",
        "PORTFOLIO_UPDATE_READBACK",
        "PREPARATION_PREVIEW",
        "RECORD_LIST",
        "RECORD_SHOW",
        "REFLECTION_READ",
        "REPORT",
        "RESEARCH_HISTORY",
        "RESEARCH_INPUTS",
        "RESEARCH_INPUT_READBACK",
        "RESEARCH_STRATEGY_CONTROLS",
        "RESEARCH_STRATEGY_READBACK",
        "RESEARCH_UPDATE_AUTOMATION_READBACK",
        "RESEARCH_UPDATE_READBACK",
        "RESULTS",
        "ROAD_PROPOSE",
        "STATUS",
        "STORAGE_CAP_SHOW",
        "STORAGE_READBACK",
        "STRATEGY_CALIBRATION_READBACK",
        "STRATEGY_LIMITS",
        "STRATEGY_SCORE_READBACK",
        "STRATEGY_WATCH",
        "TASKS",
        "TASK_GUARDIAN",
        "TASK_INCIDENTS",
        "TASK_RECOVERY",
        "UPGRADE_OVERVIEW",
        "USAGE_READING",
        "WORKSPACE_BACKUPS",
        "WORKSPACE_PREPARE_READBACK",
        "WORKSPACE_SHOW",
        # /reads
    }
)
"""Operations whose `effect` is no change (operations.py), never recorded as activity. Written
from it here, since every command loads this module as it starts and none of them that table.

The browser polls several of these every few seconds; recording them would fill
the ledger with the observer's own reads. A refused read is still not activity:
the caller already holds the refusal.
"""


CHECKED: Final = "The workspace checked is {subject}; serve it with {subject}."
OTHER_BOUND: Final = (
    "This Session is bound to another workspace, {subject}: name that one with --workspace to "
    "use its Host."
)


def add_residency_options(parser: ArgumentParser) -> None:
    """Expose the same launch mode switches at both Host entry points."""
    residency = parser.add_mutually_exclusive_group()
    residency.add_argument(
        "--resident", action="store_true", help="Keep the Host resident after it becomes idle."
    )
    residency.add_argument(
        "--no-resident", action="store_true", help="Use the default idle shutdown for this launch."
    )


def _terminal_prefix(workspace: Path | None) -> list[str]:
    """What a command for a terminal starts with: this installation's own, on this workspace."""
    named = "<dir>" if workspace is None else str(workspace.resolve())
    return [*command_prefix(), "--lang", ANSWER_LANGUAGE.get(), "--workspace", named]


def terminal_restore_command(workspace: Path, generation: str) -> list[str]:
    """The restore of a folder's own backup again, whole, into a new folder beside it."""
    beside = workspace.resolve()
    names = (beside.with_name(f"{beside.name}-{number}") for number in itertools.count(2))
    target = next(folder for folder in names if not folder.exists())
    named = ["--generation", generation, "--dir", str(target)]
    return [*_terminal_prefix(workspace), "backup", "restore", *named]


def terminal_serve_command(
    workspace: Path | None,
    *,
    port: int = 0,
    new_research: bool = False,
    detach: bool = True,
) -> list[str]:
    """The same documented serve action for configure and a Host's terminal refusal; an app that
    keeps the command itself running takes it without `detach`."""
    return [
        *_terminal_prefix(workspace),
        "serve",
        "--port",
        str(port),
        "--no-browser",
        *(["--detach"] if detach else []),
        *(["--new-research"] if new_research else []),
    ]


def host_checked(detail: str, workspace: Path) -> str:
    """A no-Host answer's words, naming the workspace it checked and how to serve it.

    Args:
        detail: The refusal's own words.
        workspace: The workspace the client looked for a Host in.

    Returns:
        The words in the command's language, with the Session's bound workspace where another.
    """
    checked, bound = workspace.resolve(), BOUND_WORKSPACE.get()
    serve = [*command_prefix(), "--workspace", str(checked), "serve", "--no-browser", "--detach"]
    words = str(worded(CHECKED)).replace("{subject}", str(checked), 1)
    words = words.replace("{subject}", f"`{join(serve, shell())}`")
    if bound not in {None, checked}:
        words += " " + str(worded(OTHER_BOUND)).replace("{subject}", str(bound))
    return f"{worded(detail)} {words}"


def _no_host_recovery(
    refusal: ClientRefusal,
    workspace: Path,
    project: Path | None,
    *,
    read: dict[str, object] | None = None,
) -> tuple[ClientRefusal, dict[str, Any]]:
    """Offer the existing start, followed by the read of admitted work or the original line."""
    checked = workspace.resolve()
    root = data_root().resolve()
    prefix = list(entry(checked, ("--data-root", str(root)), full=True))
    argv = [*prefix, "serve", "--no-browser", "--detach"]
    session = agent_session(cli_invocation.environment())
    requests: dict[str, Any] = {}
    facts: dict[str, Any] = {"next_requests": requests}
    commands: dict[str, str] = {}
    server_message = agent_app(session[0] if session else None).behavior.windows_server_start
    if os.name == "nt" and server_message:
        project = project if project is not None else cli_invocation.cwd().resolve()
        if _held_start_uses_root(checked, project, root):
            action = "SERVE_WITH_THE_MCP_TOOL"
            requests["serve"] = {
                "mcp_tool": {
                    "server": "alphalattice",
                    "name": "serve_workspace",
                    "arguments": {"workspace": str(checked)},
                }
            }
            detail = str(worded(server_message))
        else:
            action = "RUN_TERMINAL_COMMAND_FROM_ANOTHER_TERMINAL"
            facts["terminal_command"] = argv
            if read is not None:
                requests["serve"] = {"terminal_command": argv}
            detail = str(worded("cli.host_start_in_person_terminal")).format(
                command=join(argv, shell()), project=project
            )
    else:
        action = refusal.next_action
        requests["serve"] = {"argv": argv}
        detail = str(worded("cli.host_start_with_launcher")).format(command=join(argv, shell()))
        commands["serve"] = join(argv, shell())
    if read is None:
        requests["retry"] = {"prefix": prefix}
        if again := LINE_AGAIN.get()():  # no Host took it, so it is sent for the first time
            commands["retry"] = again
        detail += " " + str(worded("cli.host_retry_with_launcher")).format(
            prefix=join(prefix, shell())
        )
    else:
        requests["read"] = read
        detail += " " + str(worded("cli.host_inspect_work"))
        if line := command(read, prefix=tuple(prefix)):
            if "serve" in commands:
                commands["read"] = line
            else:
                # An MCP call or a person's terminal is the start, never this shell's command.
                detail += f" `{line}`"
        action = _INSPECT if action == refusal.next_action else action
    if commands:
        facts["next_commands"] = commands
    if (bound := BOUND_WORKSPACE.get()) not in {None, checked}:
        detail += " " + str(worded(OTHER_BOUND)).replace("{subject}", str(bound))
    return refusal._replace(detail=detail, next_action=action), facts


def _held_start_uses_root(workspace: Path, project: Path, root: Path) -> bool:
    """Offer a held start only when it can serve the same workspace and data root."""
    if not workspace_in_project(workspace, project):
        return False
    try:
        held = held_serve_data_root(workspace, project)
        return held is not None and held.is_absolute() and held.resolve() == root
    except (WorkspaceDataRootRefusal, OSError, RuntimeError):
        return False


STORE_WORK: Final[Mapping[str, tuple[str, str]]] = {
    "WORKSPACE_BACKUP": ("WORKSPACE_BACKUPS", "local_client.backup_may_still_run"),
    "STORAGE_PLAN": ("STORAGE_READBACK", "local_client.storage_may_still_run"),
    "STORAGE_CONFIRM": ("STORAGE_READBACK", "local_client.storage_may_still_run"),
}
"""The requests that do a whole store's work before they answer and have no Task to follow. Each is
waited for as a followed Task is, to `--max-wait`; where its answer is lost all the same, the read
that says what is done, which waits for no such work, and the words that say so."""


def _task_read_after_delivery(document: Mapping[str, Any]) -> dict[str, Any]:
    task = document.get("task_id")
    return {"operation": "STATUS", "task_id": task} if task else {"operation": "TASKS"}


def client_failure(
    code: str,
    document: Mapping[str, Any],
    cause: BaseException | None,
    request_timeout: float,
    answered: bool,
    workspace: Path | None = None,
    *,
    sent_work: Mapping[str, Any] | None = None,
    project: Path | None = None,
) -> tuple[ClientRefusal, dict[str, Any]]:
    """Offer a lost read or keyed member submit again; inspect other work before resending."""
    known: dict[str, Any] = {}
    key = document.get("committee_key")
    member_retry = (
        code == DELIVERY_LOST
        and not answered
        and document.get("operation") == "AGENT_ANSWER_SUBMIT"
        and isinstance(key, str)
        and re.fullmatch(r"[0-9a-f]{32}", key) is not None
        and isinstance(document.get("agent_answer"), dict)
        and bool(document.get("bundle_directory"))
    )
    if code == "local_client.document_unreadable":
        known = {"next_requests": {"schema": schema_request(document.get("operation"))}}
    elif code.startswith("local_client.review_answers_missing:"):
        # The named strategy's last published review, read with its own date.
        package = code.partition(":")[2]
        last = {"history_kind": "CRO_REVIEW", "history_limit": 1, "strategy_package_id": package}
        known = {"next_requests": {"last_review": {"operation": "RESEARCH_HISTORY", **last}}}
    elif code == CONTACT_TIMEOUT:
        known = {
            "transport_reason": "HTTP_WAIT_EXPIRED",
            "request_timeout_seconds": request_timeout,
        }
        if again := LINE_AGAIN.get()():
            known["next_command"] = again
    elif code == ROAD_WAIT_EXPIRED:
        known = {
            "wait_status": "MAX_WAIT_REACHED",
            "next_requests": {"retry": dict(document)},
        }
    elif code == "local_client.flow_deadline":
        known = {"next_requests": {"read": _task_read_after_delivery(document)}}
    elif code in {HOST_ABORTED, TREE_MEMORY_LIMIT}:
        known = {
            "transport_state": "CONFIRMED_HOST_LOSS",
            "host_end_cause": code,
            "next_requests": {"read": _task_read_after_delivery(document)},
        }
    elif code == DELIVERY_LOST:
        read = not answered and document.get("operation") in READ_OPERATIONS
        code = "local_client.connection_lost_read" if read else code
        known = {
            "transport_state": "AMBIGUOUS",
            "transport_reason": "HTTP_WAIT_EXPIRED"
            if isinstance(cause, TimeoutError)
            else "CONNECTION_INTERRUPTED",
            "request_timeout_seconds": request_timeout,
            "operation_outcome": "UNKNOWN",
            "guidance": (
                "--request-timeout may increase this read's HTTP waiting."
                if read
                else "Inspect the same Task before resubmitting work. For a read-only "
                "request, --request-timeout may increase HTTP waiting, not the Task budget."
            ),
        }
        if read:
            known["next_requests"] = {"read": dict(document)}
        elif not member_retry and (not answered or document.get("task_id")):
            known["next_requests"] = {"read": _task_read_after_delivery(document)}
    refusal = client_refusal(code)
    if code == DELIVERY_LOST and isinstance(cause, TimeoutError):
        refusal = refusal._replace(detail=str(worded("local_client.request_deadline_ambiguous")))
    if code == DELIVERY_LOST and not answered and document.get("operation") in STORE_WORK:
        read_of, words = STORE_WORK[str(document["operation"])]
        outcome: Outcome = "NO_ANSWER" if isinstance(cause, TimeoutError) else "NO_HOST"
        refusal = ClientRefusal(outcome, READ_WHAT_IS_DONE, str(worded(words)))
        known["next_requests"] = {"read": {"operation": read_of}}
        known["guidance"] = "Read what is done before sending the command again."
    if member_retry:
        refusal = ClientRefusal(
            "NO_HOST",
            RESEND_KEYED,
            "The submission outcome is unknown. Run the same bundle submit with its key and "
            "unchanged answer file once; if still refused, return the failure code to your lead.",
        )
        known["guidance"] = "Resend the same keyed bundle submission once; change nothing."
        if workspace is not None:
            checked, bound = workspace.resolve(), BOUND_WORKSPACE.get()
            detail = f"{refusal.detail} The workspace checked is {checked}."
            if bound not in {None, checked}:
                detail += " " + str(worded(OTHER_BOUND)).replace("{subject}", str(bound))
            refusal = refusal._replace(detail=detail)
    elif code == "local_client.service_not_running" and (answered or sent_work is not None):
        read_request = _task_read_after_delivery(document if sent_work is None else sent_work)
        if workspace is not None:
            refusal, known = _no_host_recovery(refusal, workspace, project, read=read_request)
        else:
            refusal = refusal._replace(
                next_action=_INSPECT, detail=str(worded("cli.host_inspect_work"))
            )
            known["next_requests"] = {"read": read_request}
    elif workspace is not None and code == "local_client.service_not_running":
        refusal, known = _no_host_recovery(refusal, workspace, project)
    elif workspace is not None and refusal.outcome == "NO_HOST":
        refusal = refusal._replace(detail=host_checked(refusal.detail, workspace))
    return refusal, known


def _workspace_opened() -> dict[str, Any]:
    """That this command opened a place for what it was asked, or a workspace for its work, and
    where."""
    opening = OPENING.get()
    if opening is None or not opening.made:
        return {}
    folder = str(opening.workspace)
    kept = project_asked_in(opening.workspace) is not None
    code = "local_client.workspace_opened" if kept else "cli.workspace_opened"
    said = str(worded(code)).format(workspace=folder)
    return {"workspace_opened": {"workspace": folder, "detail": said}}


_COMMAND_FIELDS: Final = ("next_command", "stop_command", "serve_command", "restore_command")


_THEIR_WORDS: Final = re.compile(r"<[^<>]*\btheir (?:own )?words>")


def for_one_shell(answer: Mapping[str, Any]) -> dict[str, Any]:
    """The shell an answer's commands are written for, where not every one on this system reads
    them; and, where one leaves a place for somebody's own words, what a shell does to some."""
    offered = answer.get("next_commands") or ()
    lines = [*(offered.values() if isinstance(offered, Mapping) else offered)]
    lines += [answer.get(one) for one in _COMMAND_FIELDS]
    lines = [line for line in lines if isinstance(line, str)]
    said, shell_name = {}, one_shell(*lines)
    if shell_name is not None:
        said["commands_for"] = str(worded("cli.commands_for")).format(shell=shell_name)
    if any(_THEIR_WORDS.search(str(line)) for line in (*lines, *(answer.get("ask_now") or ()))):
        said["their_words"] = str(worded("cli.their_words"))
    return said


def _read_here() -> dict[str, Any]:
    """Which workspace a line that named none was answered from."""
    workspace, opening = READ_HERE.get(), OPENING.get()
    if workspace is None or (opening is not None and opening.made):  # which says it itself
        return {}
    return {"read_here": str(worded("cli.read_here")).format(workspace=workspace)}


def envelope(
    *,
    operation: str | None,
    outcome: Outcome,
    body: dict[str, Any] | None,
    elapsed_seconds: float,
    display: dict[str, Any] | None = None,
    status: str | None = None,
    failure_code: str | None = None,
    detail: str | None = None,
    request: Mapping[str, Any] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """Wrap an owner answer in the CLI's stable envelope.

    Args:
        operation: The operation sent, if one was admitted.
        outcome: The CLI outcome category.
        body: The owner's full answer, when available.
        elapsed_seconds: The command's elapsed time.
        display: Optional compact projection to show under ``data``.
        status: Optional status override for a client-side answer.
        failure_code: Optional client-side failure code.
        detail: Optional client-side explanation.
        request: The sent fields, used only to match announced interface retirements.
        extra: Additional stable envelope fields.

    Returns:
        The answer with status, failure, next requests, and timing beside data.
    """
    call = CLI_CALL.get()
    if call is not None and call.workspace_purpose is not None:
        context = extra.get("context", {})
        extra["context"] = {**context, "purpose": call.workspace_purpose}
    owner = body or {}
    if detail is None and operation == "GOAL_SUBMIT" and owner.get("status") == "INCOMPLETE":
        detail = next(
            (item["detail"] for item in owner.get("missing", ()) if "detail" in item), None
        )
    if (
        operation == "AGENT_ANSWER_SUBMIT"
        and not refused(owner)
        and owner.get("answer_status", owner.get("status")) in {"ACCEPTED", "DONE"}
    ):
        outcome = "OK"  # Submission succeeded; outcome_of still follows the review Task.
    titles: dict[str, str] = {}
    if body is not None:
        from alphalattice.interface.local_application.labels import (  # lazy: installed names
            titles_in,
        )

        # What it installs, named by the label table beside the ids the answer keeps.
        titles = titles_in(body, chinese=ANSWER_LANGUAGE.get() == "zh")
    code = failure_code or refusal_code(owner) or owner.get("latest_failure_code")
    if detail is None and code == "feature_input.panel_sector_below_minimum":
        cause = owner.get("failure_cause")
        if isinstance(cause, Mapping) and isinstance(cause.get("detail"), str):
            detail = cause["detail"]
    if (
        detail is None
        and code
        and refused(owner)
        and not (owner.get("detail") or owner.get("message"))
    ):
        detail = worded_refusal(owner).get("detail")
    answer = cli_answer(
        operation=operation,
        outcome=outcome,
        body=body,
        elapsed_seconds=elapsed_seconds,
        display=display,
        status=status,
        failure_code=failure_code,
        detail=detail,
        request=request,
        titles=titles,
        launches=SESSION_LAUNCHES.get(),
        owner_refusal=refusal_code(owner),
        present=functools.partial(_refusal_sentence, code),
        project_error=error_projection,
        notices=deprecation_notices,
        extra=extra
        | ({"workbench": offer} if (offer := WORKBENCH_OFFER.get()) else {})
        | ({"person_review": told} if (told := PERSON_WORDS.get()) else {})
        | _workspace_opened()
        | _read_here(),
    )
    answer |= for_one_shell(answer)
    if (said := REFUSAL_SAID.get()) is not None:
        code = str(answer["failure_code"] or refusal_code(owner) or answer["status"])
        said[:] = [code.partition(":")[0]]  # what follows may be the caller's own word
    return answer


STEP_FIELDS: Final = (
    "status",
    "next_action",
    "detail",
    "failure_code",
    "configuration_field",
    "configuration_file",
    "waiting_on",
    "wait_status",
    "next_commands",
    "next_templates",
    "pm_key",
)
"""An answer's step, which every printed answer leads with: where it stands, the next move and
its exact commands, whom a wait waits on, and the key a role's next command needs."""


def _stdout_json(
    value: object, *, default: Callable[[object], Any] | None = None, indent: int | None = None
) -> str:
    """Serialize CLI stdout using the answer's stream policy."""
    utf8 = ANSWER_LANGUAGE.get() == "zh" and ANSWER_USES_UTF8.get()()
    return json.dumps(value, default=default, indent=indent, ensure_ascii=not utf8)


def _utf8_json_bytes(text: str) -> bytes:
    """Escape lone surrogates when encoding the printed answer."""
    return text.encode("utf-8", errors="backslashreplace")


def printed_json(
    value: object, *, default: Callable[[object], Any] | None = None, indent: int | None = None
) -> str:
    """Serialize the displayed answer as text safe to write to stdout."""
    text = _stdout_json(value, default=default, indent=indent)
    return text if text.isascii() else _utf8_json_bytes(text).decode("utf-8")


def printed_size(value: object, *, default: Callable[[object], Any] | None = None) -> int:
    """Count the bytes occupied by the displayed JSON before its line ending."""
    text = _stdout_json(value, default=default)
    return len(text) if text.isascii() else len(_utf8_json_bytes(text))


def answer_json(
    answer: Mapping[str, Any], *, default: Callable[[object], Any] | None = None
) -> str:
    """Serialize the command's displayed answer as JSON."""
    return printed_json(display_answer(answer, default=default), default=default)


def display_answer(
    answer: Mapping[str, Any], *, default: Callable[[object], Any] | None = None
) -> dict[str, Any]:
    """Place the answer's step first, then its envelope metadata, then data, without changing
    keys or values: an agent that reads only the head of the line still has its next move.
    The step fields the owner keeps in `data` (a PM's key, a wait's status) lead `data`, and a
    compact display's own `data`, where they live."""
    leading = (
        *STEP_FIELDS,
        "report_page",
        "task_id",
        "operation",
        "outcome",
        "person_review",
        "workbench",
        "output_file",
    )
    fields = {**{name: answer[name] for name in leading if name in answer}, **answer}
    if "data" in fields:
        data = _step_first(fields.pop("data"))
        if isinstance(data, dict) and "data" in data:
            data["data"] = _step_first(data["data"])
        fields["data"] = data
    if READ_VIEW.get()[0] == "full" and "surface_version" not in fields:
        fields.update(deprecation_notices(fields.get("operation"), fields, {}))
    if READ_VIEW.get()[0] == "summary":
        render = READ_VIEW.get()[2]
        assert render is not None
        fields = render(fields, default=default)
    return fields


def _step_first(part: Any) -> Any:
    """A mapping with its step fields first, its keys and values unchanged; anything else as is."""
    if not isinstance(part, dict):
        return part
    return {**{name: part[name] for name in STEP_FIELDS if name in part}, **part}


@functools.cache
def _zh() -> Mapping[str, str]:
    """The Chinese table's entries; a context-prefixed key (`tp|Queued`) is a page's own."""

    def decoded(literal: str) -> str:
        return str(json.loads(literal) if literal.startswith('"') else ast.literal_eval(literal))

    text = _ZH_TABLE.read_text(encoding="utf-8")
    return MappingProxyType(
        {decoded(key): decoded(value) for key, value in _ZH_ENTRY.findall(text)}
    )


def tool_name(line: str) -> str:
    """A command's MCP tool name: its words joined by underscores (`bundle submit`,
    `bundle_submit`), so a tool reads as the command an agent already knows; a question's is its
    verb alone (`analyze look`, `look`)."""
    return line.removeprefix("analyze ").replace("-", "_").replace(" ", "_")


def worded(detail: str | None, *, slots: Mapping[str, object] | None = None) -> str | None:
    """An answer's detail in the command's language (`ANSWER_LANGUAGE`, U19).

    Args:
        detail: English source text or a registered MESSAGE id.
        slots: Values for a registered message's arguments.

    Returns:
        The id's requested locale, or legacy Chinese under `--lang zh`; unregistered
        source text stays unchanged. A PERSON_QUESTION id is never a message lookup.
    """
    if detail is None:
        return None
    words = catalog_words().get(detail)
    if words is not None:
        locale: Literal["en", "zh-CN"] = "zh-CN" if ANSWER_LANGUAGE.get() == "zh" else "en"
        if slots is None and locale == "zh-CN":
            one = catalog_words("one").get(detail)
            if one and detail == one.get("en") and detail != words["en"] and "{" not in detail:
                return filled(detail, {one["by"]: 1}, locale=locale)
        return words[locale] if slots is None else filled(detail, slots, locale=locale)
    return _chinese(detail) if ANSWER_LANGUAGE.get() == "zh" else detail


def _refusal_sentence(code: str | None, detail: str | None) -> str | None:
    """Read a recorded refusal under its own code if that code still accounts for its words."""
    if ANSWER_LANGUAGE.get() == "zh" and detail and isinstance(code, str):
        key, separator, subject = code.partition(":")
        only = message_catalog.id_only_messages()
        # The floor's code tail names the rule; its detail carries the repair as the subject.
        qualified = (
            f"committee.{subject.lower()}.detail" if key == "committee.message_refused" else code
        )
        if separator and qualified in only:
            fixed, slots = message_catalog.sentence_parts(catalog_words()[qualified]["en"])
            if (
                slots == ("subject",)
                and detail.startswith(fixed[0])
                and detail.endswith(fixed[-1])
                and (parts := _sentence_slots(detail, fixed))
            ):
                return worded(qualified, slots={"subject": _chinese(parts[0])})
        if key in only:
            row = catalog_words()[key]
            if message_catalog.sentence_parts(row["en"])[1] == ("subject",):
                for value in dict.fromkeys(
                    (subject, subject.replace("..", " to ") or "its components")
                ):
                    english = filled(key, {"subject": value}, locale="en")
                    if detail == english:
                        return worded(key, slots={"subject": value})
                    # Task Control keeps only the first 500 characters of a stop's words.
                    # A final subject can therefore be shorter in the recorded text.
                    if (
                        len(detail) == 500
                        and row["en"].endswith("{subject}")
                        and english.startswith(detail)
                    ):
                        width = len(english) - len(detail)
                        return worded(key, slots={"subject": value[:-width]})
    return worded(detail)


def _chinese(detail: str) -> str:
    """Read a sentence or subject part through the same Chinese keys."""
    if (registered := catalog_words().get(detail)) is not None:
        return registered["zh-CN"]
    table = _zh()
    if detail in table:
        return table[detail]
    forms, legacy, checks = _zh_templates()
    if (sentence := _registered_chinese(detail, table, forms, checks)) is not None:
        return sentence
    for template, slots, words in legacy:
        found = template.fullmatch(detail)
        if found is not None:
            for slot, part in zip(slots, found.groups(), strict=True):
                subject = "\uff1b".join(_chinese(need) for need in part.split("; "))
                words = words.replace(slot, subject, 1)
            return words
    return detail


class _Sentence(NamedTuple):
    fixed: tuple[str, ...]
    slots: tuple[str, ...]
    chinese: str
    count_slot: str | None
    one: str | None
    implicit_one: bool


def _registered_chinese(
    detail: str,
    table: Mapping[str, str],
    forms: tuple[_Sentence, ...],
    checks: Mapping[str, str],
) -> str | None:
    words = catalog_words()
    for form in forms:
        prefix, suffix = form.fixed[0], form.fixed[-1]
        if not detail.startswith(prefix) or not detail.endswith(suffix):
            continue
        if len(form.slots) == 1 and not suffix and detail == prefix.rstrip():
            # Older responses can end with an empty subject whose preceding space was trimmed.
            return form.chinese.replace("{" + form.slots[0] + "}", "").strip()
        parts = _sentence_slots(detail, form.fixed)
        if parts is not None:
            seen: dict[str, list[str]] = {}
            for name, value in zip(form.slots, parts, strict=True):
                known = table.get(value) or checks.get(value)
                reading = known or words.get(value, {}).get("zh-CN", value)
                seen.setdefault(name, []).append(reading)
            if form.implicit_one and form.count_slot is not None:
                seen.setdefault(form.count_slot, ["1"])
            count = seen.get(form.count_slot or "", [""])[0]
            chinese = (
                form.one if form.one and count.strip().lower() in ("1", "one") else form.chinese
            )
            return _place_readings(chinese, seen)
    return None


def _sentence_slots(detail: str, fixed: tuple[str, ...]) -> tuple[str, ...] | None:
    """An anchored sentence's slots. Take the earliest literal that leaves its suffix intact."""
    if len(fixed) == 1:
        return () if detail == fixed[0] else None
    left, end = len(fixed[0]), len(detail) - len(fixed[-1])
    values = []
    if left > end:
        return None
    for part in fixed[1:-1]:
        right = detail.find(part, left, end)
        if right < 0:
            return None
        values.append(detail[left:right])
        left = right + len(part)
    values.append(detail[left:end])
    return None if any("\r" in one or "\n" in one for one in values) else tuple(values)


def _place_readings(chinese: str, seen: dict[str, list[str]]) -> str:
    """Fill each named occurrence once, preserving reordered or repeated Chinese slots."""
    positions: dict[str, int] = {}

    def reading(match: re.Match[str]) -> str:
        name = match[1]
        values = seen.get(name)
        if not values:
            return match[0]
        at = positions.get(name, 0)
        positions[name] = at + 1
        return "\0" + values[min(at, len(values) - 1)] + "\0"

    return message_catalog.joined_words(re.sub(r"\{(\w+)\}", reading, chinese))


def _registered_sentences() -> tuple[_Sentence, ...]:
    """Cache the catalog's filled forms, including the text of previously stored replies."""
    words, ones = catalog_words(), catalog_words("one")
    only = message_catalog.id_only_messages()
    forms: dict[str, _Sentence] = {}
    for key, row in words.items():
        if key in only or " " in key or "{" in key:
            continue
        one = ones.get(key, {})
        for english, single in ((one.get("en", ""), True), (row["en"], False)):
            if not english or english in forms or ("{" not in english and not single):
                continue
            parts, slots = message_catalog.sentence_parts(english)
            if slots and not message_catalog.sentence_anchor(parts):
                continue
            forms[english] = _Sentence(
                parts, slots, row["zh-CN"], one.get("by"), one.get("zh-CN"), single
            )
    return tuple(sorted(forms.values(), key=lambda form: -sum(map(len, form.fixed))))


@functools.cache
def _zh_templates() -> tuple[
    tuple[_Sentence, ...],
    tuple[tuple[re.Pattern[str], tuple[str, ...], str], ...],
    Mapping[str, str],
]:
    """Read the catalog's filled forms, the remaining legacy subject keys, and what each check of
    a price found, by its English, once."""
    legacy = tuple(
        (re.compile("(.+?)".join(map(re.escape, key.split("{subject}")))), slots, value)
        for key, value in _zh().items()
        if (slots := tuple(re.findall(r"\{subject\}", key)))
    )
    words = catalog_words()
    checks = {row["en"]: row["zh-CN"] for key, row in words.items() if key.startswith(_CHECK)}
    return _registered_sentences(), legacy, checks


def schema_request(operation: str | None = None) -> dict[str, str]:
    """Read the known operation's form, or discover the whole catalogue."""
    return {"operation": "OPERATION_LIST", **({"schema_operation": operation} if operation else {})}


def schema_families() -> tuple[str, ...]:
    """The first component of each registered operation name."""
    return tuple(sorted({name.partition("_")[0] for name in command_table()["fields"]}))


def operation_field_words(name: str, words: str, operation: str | None) -> str:
    """Use the meaning of a shared field for the operation taking it."""
    if name == "names" and operation in {"ANALYZE_COMPARE", "ANALYZE_RELATE", "ANALYZE_FORETELL"}:
        return words.replace(
            "`book` (your latest research positions)", "`book` (the strategy in use)"
        )
    if name == "strategy_package_id" and operation == "STRATEGY_WATCH":
        return "A strategy at work, by its name, its file such as `strategies/mine.py`, or its id."
    return words


def operation_schema(
    schema: dict[str, Any],
    fields: list[str],
    *,
    operation: str | None = None,
    required: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Keep the selected fields and their transitive definitions."""
    properties = {name: schema["properties"][name] for name in fields}
    if "names" in properties and (words := properties["names"].get("description")):
        properties["names"] = properties["names"] | {
            "description": operation_field_words("names", words, operation)
        }
    if operation is not None:
        properties["operation"] = {
            "type": "string",
            "const": operation,
            "description": "This operation, by its name.",
        }
    for name in required:
        spec = properties[name]
        if "anyOf" in spec:
            kept = [option for option in spec["anyOf"] if option.get("type") != "null"]
            spec = {k: v for k, v in spec.items() if k not in {"anyOf", "default"}}
            properties[name] = {
                **spec,
                **(kept[0] if len(kept) == 1 else {"anyOf": kept}),
            }
    definitions: dict[str, Any] = {}
    pending: list[Any] = [properties]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            reference = value.get("$ref")
            if isinstance(reference, str) and reference.startswith("#/$defs/"):
                name = reference.removeprefix("#/$defs/")
                if name not in definitions:
                    definitions[name] = schema["$defs"][name]
                    pending.append(definitions[name])
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
    groups = command_table()["alternatives"].get(operation, [])
    return {
        "properties": properties,
        "$defs": definitions,
        **({"oneOf": [{"required": group} for group in groups]} if groups else {}),
    }


GIVEN_AGAIN: Final = frozenset({"filing_phrases", "filing_years", "strategy_vary"})
"""The lists whose option is given once for each of their parts, as it is written."""
FLAG_KEPT: Final = frozenset({("STRATEGY_WATCH",)})
"""The commands whose name in first place was a flag in a release, which still reads."""
SAID_FIELDS: Final = frozenset({"file_kind"})
"""A stored judgment may hold a kind. The command takes the file's workspace-relative name."""


def model_judgment_fields(request: Mapping[str, Any]) -> dict[str, Any]:
    """Express an older model judgment in the surviving command's fields."""
    fields = {key: value for key, value in request.items() if key != "file_kind"}
    name = fields.get("strategy_file")
    if isinstance(name, list | tuple) and len(name) == 1:
        name = name[0]
    if isinstance(name, str):
        fields["strategy_file"] = f"models/{name.removeprefix('models/').removesuffix('.py')}.py"
    return fields


@functools.cache
def command_table() -> dict[str, Any]:
    """Read the generated CLI operation contract.

    Returns:
        Each command's operation, each operation's fields, and each field's
        types from ``operations.json``, held by the operation registry gate.
    """
    table: dict[str, Any] = json.loads(
        Path(__file__).with_name("operations.json").read_text(encoding="utf-8")
    )
    return table


DECLARATION_OPERATION_EXCEPTIONS: Final = {
    "EXPERIMENT_READBACK": "This reads a study Task's results, not its editable declaration; "
    "study export saves the study declaration, and study show --plan saves a retained preview.",
    "FEATURE_CATALOG_BUILD_READBACK": "This reads a Feature build Task's results, not an "
    "editable catalog; feature controls or feature show --plan reads the catalog declaration.",
}
"""Non-declaration routes of shared commands: refuse --save-declaration before sending."""


@functools.cache
def declaration_contracts() -> dict[str, Any]:
    """Read the registered declaration answers and their deliberate unavailable states.

    Returns:
        Each operation whose answer declares YAML or a template, with its answer contract.
    """
    rows: dict[str, Any] = json.loads(
        Path(__file__).with_name("answers.json").read_text(encoding="utf-8")
    )
    common = rows.pop("$defs")
    return {
        operation: row | {"fields": [*row["fields"], *common.values()]}
        for operation, row in rows.items()
        if any(field["name"] in {"yaml", "template"} for field in row["fields"])
    }


def declaration_operations() -> frozenset[str]:
    """Name the operations whose commands can save an editable declaration.

    Returns:
        The operation set generated from the answer registry.
    """
    return frozenset(declaration_contracts())


class OccupiedHost(TypedDict, total=False):
    workspace: str
    stop_command: str
    serve_command: str
    build_version: str
    build_code: str


class WorkspaceAbsence(NamedTuple):
    """The missing workspace path and the Session context for its refusal."""

    named: Path
    bound: Path | None
    binding_project: Path | None


class LocalResearchClientError(ValueError):
    """A bounded client failure, never an exception containing connection secrets."""

    document_location: dict[str, int | str] | None = None
    document_size: dict[str, int | None] | None = None
    """Oversized document bytes (None for stdin) and limit_bytes."""
    short_reference: dict[str, object] | None = None
    """Ambiguous short reference: field, value and candidates."""
    sections: list[str] | None = None
    """The available sibling paths when a saved answer lacks the requested section."""
    binding_context: dict[str, Any] | None = None
    workspace_absence: WorkspaceAbsence | None = None
    workspaces_here: Sequence[Path] | None = None
    reached_by_link = False
    """The research workspaces that stand where a line that names none was typed."""
    occupied_host: OccupiedHost | None = None
    next_commands: list[str] | None = None
    transport_request: dict[str, Any] | None = None
    transport_timeout: float | None = None


SQL_COMMANDS: Final = {"data ask": "DATA_ASK", "data take": "DATA_TAKE"}
SQL_ALIASES: Final = ("experience_statement", "statement", "sentence", "query")


def reconcile_sql(
    operation: object,
    fields: dict[str, Any],
    additions: Iterable[tuple[str, Any]] = (),
) -> dict[str, Any]:
    """Read the old SQL spellings for both data commands and keep just the canonical field."""
    if operation not in SQL_COMMANDS.values():
        return fields
    supplied: list[tuple[str, Any]] = [
        (key, fields[key]) for key in ("sql", *SQL_ALIASES) if key in fields
    ]
    supplied.extend(additions)
    if not supplied:
        return fields
    value = supplied[0][1]
    if any(other != value for _, other in supplied[1:]):
        names = ",".join(dict.fromkeys(key for key, _ in supplied))
        raise LocalResearchClientError("local_client.field_given_twice:" + names)
    return {**{key: val for key, val in fields.items() if key not in SQL_ALIASES}, "sql": value}


def flag(field: str) -> str:
    """A request field's command-line flag, as the grammar declares it (`--task`, `--file`).

    Args:
        field: The request field name.

    Returns:
        The field's flag.
    """
    return "--" + str(command_table()["flags"].get(field, field.replace("_", "-")))


def choices(request: dict[str, object]) -> list[str]:
    """The required fields a next request leaves to its reader.

    An owner offering a request that still needs a choice writes the field as None (an
    Alpha result's ``portfolio-draft`` needs its ``candidate_id``); an absent one is left too,
    and so is a field an object's model requires that the owner's part of it leaves out (a
    curation's ``experiment_curation.choices``).

    Args:
        request: The next request the owner offered.

    Returns:
        Each required field the request does not fill, in the registry's order.
    """
    table = command_table()
    operation = str(request.get("operation"))
    contract = table["fields"].get(operation, {})
    left = [name for name in contract.get("required", []) if request.get(name) is None]
    # What a command is asked about is left too where its list names nothing.
    shown = table["positional"].get(operation)
    if shown in contract.get("required", []) and request.get(shown) == []:
        left.append(shown)
    # One of an either-or pair is required (a plan's declaration, as YAML or as a document):
    # a request giving none leaves it, named as the owner wrote it, else the first.
    groups = table.get("alternatives", {}).get(operation, [])
    if groups and not any(all(request.get(name) is not None for name in g) for g in groups):
        offered = [name for group in groups for name in group if name in request]
        left += offered[:1] or list(groups[0][:1])
    # An object the owner fills in part leaves the rest of its model's required fields
    # (a curation's `experiment_curation` carries its receipt, not the author's choices).
    for name, inner in table.get("inner_required", {}).items():
        value = request.get(name)
        if isinstance(value, dict):
            left += [f"{name}.{key}" for key in inner if value.get(key) is None]
    return left


_KINDS: Final = (
    (bool, "boolean"),
    (int, "integer"),
    (float, "number"),
    (str, "string"),
    (dict, "object"),
    (list, "array"),
)
"""Each JSON kind by the Python type that reads as it, a boolean before the integer it is."""


def named_read(request: Mapping[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    """The CLI's copy of a read's answer, naming what it read (OP15).

    The request it sent, every field the operation takes that it gave as a value (a target, a
    reference, a revision, a session, a page), or its operation alone when it gave none,
    is kept under ``read_request``, so `--from` reads the same read again from the answer
    alone, its whole selection included, before any next request the answer offers.
    The Host's answer stays its owner's, byte for byte: an export's record, a measured delivery
    and a self-hash are sealed by their owners, and a read answers alike at every entry.

    Args:
        request: The request's fields.
        body: The owner's answer.

    Returns:
        The answer with its read's request; a refusal or another operation's answer as it is.
    """
    table = command_table()
    operation = str(request.get("operation"))
    if operation not in table["reads"] or refused(body) or "read_request" in body:
        return body
    allowed = set(table["fields"][operation]["allowed"])
    given = {
        name: shown
        for name, value in sorted(request.items())
        if name in allowed and (shown := _scalar(value)) is not None
    }
    # A read that gave no field is kept too, as its operation alone: its defaults are its
    # selection, so `--from` reads its first page again, never the next one it offers.
    return {**body, "read_request": {"operation": operation, **given}}


def _scalar(value: object) -> object:
    """A request field's value as JSON writes it, when it is a value or a list of values: a
    text, an id, a day, a number, a truth or a validated object, or a list of them;
    None for an absent field or an empty list."""
    if isinstance(value, dict):
        return value
    if isinstance(value, list | tuple):
        items = [_scalar(item) for item in value]
        return items if items and all(item is not None for item in items) else None
    if isinstance(value, bool | int | float):
        return value
    if isinstance(value, UUID | date):
        return value.isoformat() if isinstance(value, date) else str(value)
    return value if isinstance(value, str) and value else None


def exit_problem(body: dict[str, Any]) -> str | None:
    """What an answer that completes or reuses work lacks of its exit (OP18).

    A reuse, an admission or a resubmission names what holds its work: its Task, or the result
    or record it is, by an id or a hash at its top (`publication_task_id`, `observation_id`,
    `binding_hash`), or a request it offers that names one; the goal a request counted toward
    holds none of it.

    Args:
        body: The owner's answer.

    Returns:
        None when it names one; else the state that names none.
    """
    state = str(body.get("disposition") or body.get("status") or "")
    if not (state.startswith("REUSED") or state in {"ADMITTED", "RECOVERY_RESUBMITTED"}):
        return None

    def names(value: Mapping[str, Any]) -> bool:
        return any(
            isinstance(found, str)
            and found
            and key != "attributed_goal_id"
            and key.endswith(("_id", "_hash"))
            for key, found in value.items()
        )

    if names(body) or any(names(request) for request in offered_requests(body).values()):
        return None
    return f"{state} names no Task, result or record that holds its work"


def request_problem(request: Mapping[str, object]) -> str | None:
    """What keeps an offered request from being one the Host accepts as it stands.

    An offered request names an operation the Host answers and only fields that operation takes,
    each of a kind the grammar declares; a field left to its reader is None or absent
    (`choices`), never a stand-in written in its place (`<candidate_id>`).

    Args:
        request: The next request an answer offers.

    Returns:
        None when the Host accepts it as offered; else what is wrong, by field.
    """
    table = command_table()
    operation = str(request.get("operation"))
    contract = table["fields"].get(operation)
    if contract is None:
        return f"operation {request.get('operation')!r} is none the Host answers"
    problems: list[str] = []
    for name, value in request.items():
        if name == "operation" or value is None:
            continue
        if name not in contract["allowed"]:
            problems.append(f"{name} is no field of {operation}")
            continue
        kind = next(word for kind_type, word in _KINDS if isinstance(value, kind_type))
        declared = set(table["types"].get(name, ()))
        if declared and kind not in declared and not (kind == "integer" and "number" in declared):
            problems.append(f"{name} is {kind}, not {' or '.join(sorted(declared))}")
        pending: list[object] = [value]
        while pending:
            inner = pending.pop()
            if isinstance(inner, str) and STAND_IN.fullmatch(inner):
                problems.append(f"{name} holds the stand-in {inner}")
                break
            if isinstance(inner, dict):
                pending.extend(inner.values())
            elif isinstance(inner, list):
                pending.extend(inner)
    return "; ".join(problems) or None


def entry(
    workspace: str | Path,
    options: tuple[str, ...] = (),
    *,
    full: bool = False,
    action: tuple[str, ...] = (),
) -> tuple[str, ...]:
    """The client's own root command for one workspace, as a printed command starts.

    The command uses the installed tool's prefix. It names the workspace, except the one the
    agent session is bound to (`BOUND_WORKSPACE`), which the session's next command finds from
    its binding; ``options`` are the caller's other global options, which its next
    command keeps.

    Args:
        workspace: The workspace the command acts on.
        options: The global options the caller gave besides the workspace.
        full: Keep the explicit as-given workspace for another workspace's initial phase.
        action: A bundle's command with the role's tool and the Host's workspace.

    Returns:
        The command, the workspace flag with its value unless bound, and the options.
    """
    prefix = command_prefix(action=action)
    if full:
        return (*prefix, "--workspace", str(workspace), *options)
    resolved = Path(workspace).resolve()
    if not action and BOUND_WORKSPACE.get() == resolved:
        return (*prefix, *options)
    return (*prefix, "--workspace", str(resolved), *options)


LARGE_LIST: Final = "large"
"""The list a first use starts on when it is named: the S&P 500, the Nasdaq-100 and the Dow with
trained models."""


def first_use_command(
    workspace: str | Path,
    objective: str,
    named: str,
    *,
    new_research: bool = False,
    starts_on: str | None = None,
    goal: str | None = None,
) -> str:
    """The first use's command for a sentence and date, quoted through the shared CLI grammar. It
    names the list (`starts_on`) for a new first use on the large one alone: a new one starts on
    the Nasdaq-100, and one taken up again keeps its own, by its `goal`."""
    fields = ["--goal", goal] if goal else []
    fields += ["first-use", "prepare", "--sentence", objective, "--date", named]
    fields += ["--list", LARGE_LIST] if starts_on == LARGE_LIST else []
    fields += ["--new-research"] if new_research else []
    return join([*entry(workspace, tuple(fields), full=True)], shell())


# Enable when the successor comparison and proposal routes are available.
REFLECTION_OFFERS_ENABLED = False


def reflection_offer(field: str, value: str) -> dict[str, dict[str, str]]:
    """Project a filled request from the caller's already-held terminal answer."""
    if not REFLECTION_OFFERS_ENABLED:
        return {}
    return {"reflect": {"operation": "REFLECTION_READ", field: value}}


def command(
    request: dict[str, object],
    *,
    prefix: tuple[str, ...] | None = None,
    quoting: str | None = None,
    printed_options: tuple[str, ...] = (),
    include_text: bool = False,
) -> str | None:
    """A next request as the command that sends it; None for an operation the CLI lacks.

    A request that leaves a choice (`choices`) is a template. The placeholder is quoted
    as one argument, including any fields the owner already filled inside an object.
    A person's confirmation is written as the CLI relays it: their words to
    give after ``--person-said``, the question as asked, its code and id; the CLI binds the
    decision hash.

    Args:
        request: The next request the owner offered.
        prefix: What the command starts with, the checkout's entry (`entry`) when known.
        quoting: ``powershell`` or ``posix``; the current `shell` when None.

    Returns:
        The command line, every part quoted for the shell, or None.
    """
    prefix = command_prefix() if prefix is None else prefix
    operation = str(request.get("operation"))
    table = command_table()
    if operation in table["workspace_settings"] and "--goal" in prefix:
        start = prefix.index("--goal")
        prefix = prefix[:start] + prefix[start + 2 :]
    chosen = quoting or shell()
    if operation == "GOAL_SCHEMA":
        return join([*prefix, "schema", "show", "goal", *printed_options], chosen, native=True)
    if operation == "OPERATION_LIST" and not request.get("strategy_package_id"):
        selected = request.get("schema_operation")
        selector = [str(selected)] if selected else []
        return join([*prefix, "schema", "show", *selector, *printed_options], chosen, native=True)
    names = {op: name for name, ops in table["commands"].items() for op in ops}
    if operation not in names:
        return None
    words = names[operation].split(" ")
    if operation == "STRATEGY_JUDGE" and request.get("file_kind") == "model":
        request = model_judgment_fields(request)
    left = choices(request)
    # A choice inside an object is given inside that object, so its flag takes the object
    # whole, the part the owner filled shown and the fields to give named.
    inside = {name.split(".", 1)[0] for name in left if "." in name}
    shown = table["positional"].get(operation)
    parts = [*prefix, *words]
    last: list[str] = []
    declaration = None
    about = request.get(shown)
    if isinstance(about, (str, list, tuple)) and shown not in left:
        # One positional may be a file's path; where several can stand, each is a name as it is.
        # One the parser would read as an option comes last, after `--`.
        one_alone = isinstance(about, str) and "array" not in table["types"][shown]
        named = [about] if isinstance(about, str) else [str(one) for one in about]
        named = [as_given(named[0])] if one_alone else named
        if any(one.startswith("-") for one in named) and not left:
            last = ["--", *named]
        else:
            parts += named
    for key, value in request.items():
        if key in {"operation", shown} or value is None or key in inside:
            continue
        if key in table["primary"] and isinstance(value, str):
            # A declaration's text is continued from its answer (`--from`), not printed.
            if not include_text or declaration is not None:
                return None
            declaration = value
            parts += ["--file", "-"]
            continue
        if key == "person_confirmation":
            parts.extend(_relayed(value))
            continue
        if key in GIVEN_AGAIN and isinstance(value, list | tuple):
            each = [str(one) for one in value]
        else:
            each = [as_given(value) if isinstance(value, str) else _json(value)]
        for given in each:
            # A value the parser would read as an option is joined to its flag.
            parts += [f"{flag(key)}={given}"] if given.startswith("-") else [flag(key), given]
    parts += [*printed_options, *last]
    for name in left:
        if "." not in name:
            if name != shown:
                parts.append(flag(name))
            parts.append(f"<{name}>")
    for key in sorted(inside):
        if key == "person_confirmation":
            parts.extend(_relayed(request[key]))
        else:
            fields = ", ".join(name.split(".", 1)[1] for name in left if name.startswith(key + "."))
            parts.extend((flag(key), f"<{key}: {_json(request[key])} with {fields}>"))
    if declaration is not None:
        return with_stdin(parts, declaration, chosen)
    return join(parts, chosen, native=True)


def with_stdin(argv: list[str], text: str, quoting: str) -> str:
    """Offer a native command with its input attached and its argument boundaries intact."""
    sent = join(argv, quoting, native=True)
    if quoting == "powershell":
        return (
            "& { $OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
            f"{_powershell(text)} | {sent}; }}"
        )
    return f"{join(['printf', '%s', text], quoting)} | {sent}"


def _relayed(confirmation: object) -> list[str]:
    """A person's words or their placeholder, with the question as asked and its identity."""
    given = confirmation if isinstance(confirmation, dict) else {}
    words = given.get("words")
    question = given.get("shown") or given.get("question")
    if "question" in given and question is None and words is None:
        question = "<question as asked>"
    fields = (
        (
            "--person-said",
            words if isinstance(words, str) else "<person_confirmation: their words>",
        ),
        ("--asked", question),
        ("--question-code", given.get("question_code")),
        ("--question-id", given.get("question_id")),
        ("--repeat", given.get("nonce")),
    )
    parts: list[str] = []
    for option, value in fields:
        if isinstance(value, str):
            given_back = as_given(value)
            parts += [f"{option}={value}"] if value.startswith("-") else [option, given_back]
    return parts


_RETRY: ContextVar[Literal["runnable", "stdin", "none"]] = ContextVar("retry", default="runnable")
"""What the retry `output_retry` built last in this context backs, which the output refusal
raised with it words (`client_refusal`): a command run as given, one whose stdin it lacks, none."""


_STDIN_DOCUMENTS = (
    "file",
    "primary_file",
    "saved_answer",
    "from_answer",
    "from_response",
    "choices",
)


def reads_stdin(args: object) -> bool:
    """Whether the parsed command's reader takes its input stream: a document given as `-`, or
    a field read from `@-` (`cli._value`); never an argument's text (`--file request=-` names a
    file)."""
    values = vars(args).values() if hasattr(args, "__dict__") else ()
    return any(str(getattr(args, name, None)) == "-" for name in _STDIN_DOCUMENTS) or any(
        value == "@-" for value in values
    )


def replace_line_option(
    parts: list[str],
    option: str,
    value: str,
    *,
    add_missing: bool = False,
    joined: bool = False,
) -> bool:
    """Replace the effective argparse option in place, or insert it if requested."""
    end = parts.index("--") if "--" in parts else len(parts)
    for index in range(end - 1, -1, -1):
        flag, equal, _value = parts[index].partition("=")
        if len(flag) > 2 and flag.startswith("--") and option.startswith(flag):
            words = [f"{option}={value}"] if joined or equal else [option, value]
            parts[index : index + (1 if equal else 2)] = words
            return True
    if add_missing:
        parts[end:end] = [option, value]
    return add_missing


def output_retry(
    line: tuple[str, ...],
    path: Path,
    *,
    prefix: tuple[str, ...] | None = None,
    stdin: bool = False,
) -> list[str] | None:
    """Keep the parsed command, replacing only its effective output option; `stdin` says its
    reader took its input stream (`reads_stdin`), which the retry does not carry."""
    parts = list(line)
    _RETRY.set("none")
    if not replace_line_option(parts, "--output", str(path), joined=True):
        return None
    entry = command_prefix() if prefix is None else prefix
    _RETRY.set("stdin" if stdin else "runnable")
    return [join([*entry, *parts], shell(), native=True)]


def _json(value: object) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True)


SAID_BY_THEM: Final = frozenset({"person_sentence", "direction_said", "record_said", "objective"})
"""The fields that hold the person's own words: no refusal repeats them, and the line feed that ends
a text file of them is no part of them."""


def as_given(value: str) -> str:
    """A text value as the CLI reads it back: `@path` reads a file, so a leading `@` is
    doubled, the CLI's own spelling of a literal one."""
    return "@" + value if value.startswith("@") else value


OUTPUT_REPLACED = "Replaced the saved refusal at --output; accepted work was not overwritten."


def output_fields(path: Path | None, *, replaced: bool = False) -> dict[str, Any]:
    """Report a completed output write and any refusal it replaced."""
    return (
        {
            "output_file": str(path.resolve()),
            **({"output_note": worded(OUTPUT_REPLACED)} if replaced else {}),
        }
        if path is not None
        else {}
    )


_FOLLOW_RETURNS = "when the Task ends, needs a decision or recovery, or is deferred; "
"""Opening guidance before the host-specific way to wait."""


def wait_event(
    kind: str,
    read: dict[str, Any] | None,
    *,
    prefix: tuple[str, ...] | None = None,
    **facts: Any,
) -> dict[str, Any]:
    """The one line a waiter ends with: what happened and the command that reads it.

    Args:
        kind: What happened.
        read: The request that reads it, or None.
        prefix: The entry its command starts with, including its workspace.
        facts: What the event names; a None is left out.

    Returns:
        The event, its facts and its read command.
    """
    return {
        "event": kind,
        **{key: value for key, value in facts.items() if value is not None},
        "read": None if read is None else command(read, prefix=prefix),
    }


def follow_returns() -> str:
    """When a follow returns and how this host waits for it, never by polling."""
    session = agent_session(cli_invocation.environment())
    way = AGENT_HOSTS[session[0]].follow if session else None
    way = way or "let your shell wait or run this in the background"
    return f"{_FOLLOW_RETURNS}{way}, and do not poll it"


def with_read_commands(body: dict[str, Any], prefix: tuple[str, ...]) -> dict[str, Any]:
    """Add each recent item's opening command with the checkout entry and workspace."""
    for group in body.get("groups", []):
        for item in group.get("items", []):
            if isinstance(item.get("read"), dict):
                item["read_command"] = command(item["read"], prefix=prefix)
    return body


__all__ = [
    "ANSWER_LANGUAGE",
    "BROWSER_LANGUAGE",
    "CLIENT_HEADER",
    "EXIT_CODES",
    "INSTANCE_HEADER",
    "LANGUAGE_HEADER",
    "MAXIMUM_REQUEST_BODY_BYTES",
    "REFUSAL_SAID",
    "REQUEST_LANGUAGE",
    "SCHEMA_VERSION",
    "SESSION_LAUNCHES",
    "WORKSPACE_HEADER",
    "ClientRefusal",
    "Outcome",
    "choices",
    "client_refusal",
    "command",
    "command_table",
    "count_launch",
    "entry",
    "envelope",
    "exit_problem",
    "flag",
    "join",
    "named_read",
    "offered_requests",
    "outcome_of",
    "refusal_code",
    "refusal_problem",
    "refusal_words",
    "refused",
    "request_problem",
    "shell",
    "task_exit_words",
    "worded",
    "worded_refusal",
]
