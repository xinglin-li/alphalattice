"""Values a native host provider can receive and project through the plugin registry."""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Mapping
from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, JsonValue, TypeAdapter

from alphalattice.capabilities.domain_contracts.domain.base import DomainModel, ShortString
from alphalattice.protocols.plugin_contract.contracts import JsonObject


def _relative_path(value: str) -> str:
    path = PurePosixPath(value)
    if (
        not path.parts
        or path.is_absolute()
        or path.as_posix() != value
        or ".." in path.parts
        or ":" in value
        or "\\" in value
    ):
        raise ValueError("invalid native host path")
    return value


RelativePath = Annotated[ShortString, AfterValidator(_relative_path)]


class HostTelemetry(DomainModel):
    """The provider's admitted names. The receiver still prunes, validates and binds rows."""

    services: tuple[ShortString, ...]
    prefix: ShortString
    events: tuple[ShortString, ...]
    metrics: tuple[ShortString, ...]
    identity_services: tuple[ShortString, ...] = ()
    identity_attribute: ShortString | None = None

    def project_name(self, name: str, service: str | None, *, metric: bool) -> tuple[str, bool]:
        """Apply the service alias and check the profile's exact names for this signal."""
        if service in self.services and not name.startswith(self.prefix):
            name = self.prefix + name
        return name, name in (self.metrics if metric else self.events)


class HostSetupRules(DomainModel):
    """The installed provider's owned fields and declarative template rules."""

    hooks_key: ShortString
    hook_matcher_key: ShortString
    retired_hook_events: tuple[ShortString, ...]
    retired_hook_matcher: ShortString
    role_tool_field: ShortString
    role_tool_prefix: ShortString
    role_tool_suffix: ShortString
    role_tool_actions: tuple[ShortString, ...]
    permissions_key: ShortString
    workspace_directories_key: ShortString
    exporter_environment_key: ShortString

    def render_role_tools(
        self, roles: Mapping[str, str], installed: str, launcher: str
    ) -> dict[str, str]:
        """Apply the declared launch substitutions only to the named frontmatter field."""
        actions = "|".join(re.escape(action) for action in self.role_tool_actions)
        pattern = re.compile(
            r"(?<="
            + re.escape(self.role_tool_prefix)
            + r")"
            + re.escape(installed)
            + r"(?= (?:"
            + actions
            + ")"
            + re.escape(self.role_tool_suffix)
            + r")"
        )
        field = "\n" + self.role_tool_field + ":"
        projected = {}
        for name, data in roles.items():
            start = data.find(field, 3, data.find("\n---", 4)) if data.startswith("---\n") else -1
            if start >= 0:
                end = data.find("\n", start + 1)
                tools, replaced = pattern.subn(
                    lambda _: launcher, data[start + len(field) : end].strip()
                )
                if replaced:
                    data = (
                        data[:start]
                        + field
                        + " "
                        + json.dumps(tools, ensure_ascii=False)
                        + data[end:]
                    )
            projected[name] = data
        return projected


WakeStatus = Literal["queued", "missing_executable", "timeout", "start_failed", "exit_failed"]


class QueueTransport(DomainModel):
    """The registered command shape and observed outcome names of a native queue."""

    executable: ShortString
    client_names: tuple[ShortString, ...]
    channel: ShortString
    verb: ShortString
    destination_option: ShortString
    message_option: ShortString
    process_kind: ShortString
    deadline_seconds: Annotated[int, Field(gt=0, le=60)]
    missing_executable: ShortString
    missing_thread_suffix: ShortString
    missing_thread_code: ShortString
    exit_failed: ShortString
    timed_out: ShortString
    start_failed: ShortString

    def arguments(self, thread: str, line: str) -> tuple[str, ...]:
        """Keep the exact admitted destination and line as two separate operands."""
        return self.verb, self.destination_option, thread, self.message_option, line

    def outcome(
        self, thread: str, status: WakeStatus, *, detail: str | None = None
    ) -> dict[str, JsonValue]:
        """Interpret the Host's observation without attempting or repeating delivery."""
        match status:
            case "queued":
                return {"delivered": True}
            case "missing_executable":
                failure = self.missing_executable
            case "timeout":
                failure = self.timed_out
            case "start_failed":
                failure = self.start_failed
            case "exit_failed":
                missing = self.missing_thread_suffix.format(thread=thread)
                failure = (
                    self.missing_thread_code
                    if detail and detail.endswith((missing, missing + " (code -32603)"))
                    else self.exit_failed
                )
                return {"delivered": False, "failure": failure, "detail": detail}
        return {"delivered": False, "failure": failure}


class QueueReach(DomainModel):
    """The read-only process projection that can observe an exact thread."""

    scratch_prefix: ShortString
    scratch_variables: tuple[ShortString, ...]
    configure_option: ShortString
    database_key: ShortString
    verb: ShortString
    thread_option: ShortString
    output_option: ShortString
    results_key: ShortString
    thread_key: ShortString
    status_key: ShortString
    accepted: tuple[ShortString, ...]

    def arguments(self, scratch: str, thread: str) -> tuple[str, ...]:
        """Confine the probe's database and preserve the thread as an exact operand."""
        return (
            self.configure_option,
            self.database_key + "=" + json.dumps(scratch, ensure_ascii=False),
            self.verb,
            self.thread_option,
            thread,
            self.output_option,
        )

    def observes(self, output: bytes | str, thread: str) -> bool | None:
        """Distinguish a missing exact thread from an unreadable observation."""
        try:
            report = json.loads(output)
        except ValueError:
            return None
        if not isinstance(report, dict) or not isinstance(
            rows := report.get(self.results_key), list
        ):
            return None
        return any(
            isinstance(row, dict)
            and row.get(self.thread_key) == thread
            and row.get(self.status_key) in self.accepted
            for row in rows
        )


class RolloutFormat(DomainModel):
    """The admitted record kind, file layout and lineage field names."""

    layout: ShortString
    kind: ShortString
    kind_key: ShortString
    body_key: ShortString
    identity_key: ShortString
    spawn_path: tuple[ShortString, ...]
    parent_key: ShortString
    role_key: ShortString
    tools_kind: ShortString
    message_kind: ShortString
    spawn_tool: ShortString
    turn_kind: ShortString
    sandbox_path: tuple[ShortString, ...]
    read_only_sandbox: ShortString

    def reads_only(self, record: bytes | str) -> bool | None:
        """Whether a turn's record gives the session a sandbox that may only read; None for a
        record of another kind."""
        try:
            document = json.loads(record)
            if document[self.kind_key] != self.turn_kind:
                return None
            value = document[self.body_key]
            for key in self.sandbox_path:
                value = value[key]
        except (ValueError, RecursionError, LookupError, TypeError):
            return None
        return bool(value == self.read_only_sandbox)

    def spawn(self, record: bytes | str, session_id: str) -> dict[str, str | None] | None:
        """Project only lineage from an already admitted first record."""
        try:
            document = json.loads(record)
        except (ValueError, RecursionError):
            return None
        if not isinstance(document, dict) or document.get(self.kind_key) != self.kind:
            return None
        body = document.get(self.body_key)
        if not isinstance(body, dict) or body.get(self.identity_key) != session_id:
            return None
        spawn = body
        for name in self.spawn_path:
            child = spawn.get(name)
            if not isinstance(child, dict):
                return None
            spawn = child
        parent = spawn.get(self.parent_key)
        if not isinstance(parent, str) or not 0 < len(parent) <= 128:
            return None
        role = spawn.get(self.role_key)
        return {
            "parent_thread_id": parent,
            "agent_role": role if isinstance(role, str) and 0 < len(role) <= 128 else None,
        }

    def spawn_declaration(self, record: bytes | str) -> tuple[bool, JsonObject | None]:
        """The spawning tool's declaration in the record that lists a session's tools.

        Returns:
            Whether the reading ends here, at that list, at a message or at an unreadable
            record, and the declaration where the list holds one.
        """
        try:
            body = json.loads(record)[self.body_key]
            kind = body.get(self.kind_key)
        except (ValueError, RecursionError, LookupError, TypeError, AttributeError):
            return True, None
        if kind != self.tools_kind:
            return kind == self.message_kind, None
        held = [body]
        while held:
            listed = held.pop().get("tools")
            for tool in listed if isinstance(listed, list) else ():
                if isinstance(tool, dict):
                    if tool.get("name") == self.spawn_tool:
                        return True, tool
                    held.append(tool)
        return True, None


class TomlSetup(DomainModel):
    """Fields of a native TOML project and its read-only configuration layers."""

    roles_key: ShortString
    servers_key: ShortString
    instruction_key: ShortString
    hooks_key: ShortString
    hook_matcher_key: ShortString
    retired_hook_events: tuple[ShortString, ...]
    retired_hook_matcher: ShortString
    system_config: ShortString
    windows_system_config: RelativePath
    windows_system_home: ShortString
    windows_system_variable: ShortString
    root_markers_key: ShortString
    default_root_marker: ShortString
    projects_key: ShortString
    trust_key: ShortString
    trust_levels: tuple[ShortString, ShortString]
    trust_command: tuple[ShortString, ...]
    export_section: ShortString
    export_prompts_key: ShortString
    export_protocol: ShortString
    export_transport: ShortString
    export_signals: tuple[tuple[ShortString, ShortString], ...]

    def render_exporters(self, endpoint: str, headers: Mapping[str, str]) -> str:
        """Format the existing application settings using values supplied by the Host."""
        lines = [f"[{self.export_section}]", f"{self.export_prompts_key} = false"]
        for name, signal in self.export_signals:
            table = f"{self.export_section}.{name}.{self.export_transport}"
            lines += [
                "",
                f"[{table}]",
                f"endpoint = {json.dumps(endpoint + '/v1/' + signal)}",
                f"protocol = {json.dumps(self.export_protocol)}",
                f"[{table}.headers]",
            ]
            lines.extend(
                f"{json.dumps(key)} = {json.dumps(value)}" for key, value in headers.items()
            )
        return "\n".join(lines) + "\n"


class HostProfile(DomainModel):
    """Read-only declaration of the host file layout and static projection."""

    host_id: ShortString
    session_variable: ShortString
    home_variable: ShortString
    default_home: RelativePath
    session_directory: RelativePath
    configuration: RelativePath
    local_settings: RelativePath
    roles: RelativePath
    role_suffix: Literal[".md", ".toml"]
    role_model: ShortString
    role_effort: ShortString
    skill: RelativePath
    guide: RelativePath
    continuation: tuple[ShortString, ...]
    setup: HostSetupRules | None = None
    exporter_fields: tuple[tuple[ShortString, ShortString], ...]
    telemetry: HostTelemetry
    supports_wake: bool
    wake_transport: QueueTransport | None = None
    rollout: RolloutFormat | None = None
    queue_reach: QueueReach | None = None
    toml: TomlSetup | None = None

    @property
    def markdown_setup(self) -> HostSetupRules:
        """The rule set required by the markdown settings projections."""
        if self.setup is None:
            raise ValueError("native_bridge.configuration_path_invalid")
        return self.setup

    @property
    def toml_setup(self) -> TomlSetup:
        """Return the verified rules required for a TOML declaration."""
        if self.toml is None:
            raise ValueError("native_bridge.configuration_path_invalid")
        return self.toml

    @property
    def queue_transport(self) -> QueueTransport:
        """The queue profile the Host admitted for this installed host."""
        if not self.supports_wake or self.wake_transport is None:
            raise ValueError("native_bridge.configuration_path_invalid")
        return self.wake_transport

    @staticmethod
    def probe_ready(*, declaration: bool, session_bound: bool) -> bool:
        """Admit readiness only when the Host observed a declaration and exact binding."""
        return declaration and session_bound

    def role_pins(self, header: str) -> dict[str, str]:
        """Project the provider's declared pin fields from an admitted role card."""
        if not header:
            return {}
        if self.role_suffix == ".toml":
            fields = tomllib.loads(header)
        else:
            lines = header.split("\n")
            if lines[0].strip() != "---" or "---" not in lines[1:]:
                return {}
            fields = {
                key.strip(): value.strip()
                for key, _, value in (
                    row.partition(":") for row in lines[1 : lines.index("---", 1)]
                )
            }
        return {
            key: value
            for key, name in (("role_model", self.role_model), ("role_effort", self.role_effort))
            if isinstance(value := fields.get(name), str)
        }


class Describe(DomainModel):
    """Request the admitted installation's static profile."""

    operation: Literal["describe"] = "describe"


class Probe(DomainModel):
    """Request readiness from the Host's declaration and session observations."""

    operation: Literal["probe"] = "probe"
    declaration: bool
    session_bound: bool


class Session(DomainModel):
    """Project role pins for one admitted session."""

    operation: Literal["session"] = "session"
    session_id: ShortString
    role_header: str | None = None
    first_record: str | None = None


class HookSettings(DomainModel):
    """Find retired hook groups in admitted settings observations."""

    kind: Literal["retire_hooks"] = "retire_hooks"
    matchers: dict[ShortString, tuple[str | None, ...]]


class SessionCommand(DomainModel):
    """Name the printable continuation projection."""

    kind: Literal["continue"] = "continue"


class RoleTools(DomainModel):
    """Project bundle tool declarations for the entire admitted role set."""

    kind: Literal["role_tools"] = "role_tools"
    installed: str
    launchers: tuple[str, ...]
    roles: dict[str, str]


class WorkspaceDirectories(DomainModel):
    """Project additions from the workspace paths the Host has admitted."""

    kind: Literal["workspace_access"] = "workspace_access"
    admitted: tuple[str, ...]
    previously_granted: tuple[str, ...]


type SetupFields = Annotated[
    HookSettings | SessionCommand | RoleTools | WorkspaceDirectories,
    Field(discriminator="kind"),
]


class Configure(DomainModel):
    """Project fields for one existing native setup operation."""

    operation: Literal["configure"] = "configure"
    fields: SetupFields

    def projection(self, profile: HostProfile) -> dict[str, JsonValue]:
        """Derive the exact result for these admitted setup observations."""
        fields = self.fields
        if isinstance(fields, HookSettings):
            rules = profile.markdown_setup
            return {
                "removed": {
                    event: [
                        index
                        for index, matcher in enumerate(fields.matchers.get(event, ()))
                        if matcher == rules.retired_hook_matcher
                    ]
                    for event in rules.retired_hook_events
                }
            }
        if isinstance(fields, RoleTools):
            return {
                "versions": [
                    profile.markdown_setup.render_role_tools(
                        fields.roles, fields.installed, launcher
                    )
                    for launcher in fields.launchers
                ]
            }
        if isinstance(fields, WorkspaceDirectories):
            return {
                "added": [path for path in fields.admitted if path not in fields.previously_granted]
            }
        return {"argv": list(profile.continuation)}


class NativeOtlpName(DomainModel):
    """An admitted numerical signal's candidate name and service."""

    name: ShortString
    service: ShortString | None = None
    metric: bool = False


class Normalize(DomainModel):
    """Resolve native identifiers for one batch of admitted observations."""

    operation: Literal["normalize"] = "normalize"
    observations: tuple[NativeOtlpName, ...]

    def projection(self, telemetry: HostTelemetry) -> dict[str, JsonValue]:
        """Apply the same name rules used by the live receiver."""
        names: list[JsonValue] = []
        for item in self.observations:
            name, admitted = telemetry.project_name(item.name, item.service, metric=item.metric)
            names.append(name if admitted else None)
        return {"names": names}


class WakeProcessResult(DomainModel):
    """The bounded process observation held by the Host for one send attempt."""

    status: WakeStatus
    detail: Annotated[str, Field(max_length=300)] | None = None


class Wake(DomainModel):
    """Project the command or observation for one bound wake."""

    operation: Literal["wake"] = "wake"
    session_id: ShortString
    line: str | None = None
    observed: WakeProcessResult | None = None

    def projection(self, profile: HostProfile) -> dict[str, JsonValue]:
        """Describe a queue attempt or decode its observed outcome."""
        transport = profile.wake_transport
        if not profile.supports_wake or transport is None or self.line is None:
            return {"supported": profile.supports_wake}
        if self.observed is not None:
            return {
                "session_id": self.session_id,
                **transport.outcome(
                    self.session_id, self.observed.status, detail=self.observed.detail
                ),
            }
        return {
            "session_id": self.session_id,
            "argv": list(transport.arguments(self.session_id, self.line)),
            "process_kind": transport.process_kind,
            "deadline_seconds": transport.deadline_seconds,
        }


HostRequest = Annotated[
    Describe | Probe | Session | Configure | Normalize | Wake,
    Field(discriminator="operation"),
]
HOST_REQUEST = TypeAdapter(HostRequest)


class HostReply(DomainModel):
    """A bounded result for one declared operation and one registry invocation."""

    operation: Literal["describe", "probe", "session", "configure", "normalize", "wake"]
    host_id: ShortString
    value: JsonObject

    @classmethod
    def project(cls, request: HostRequest, profile: HostProfile) -> HostReply:
        """Apply the same admitted projections in the Host and guarded adapter."""
        value: dict[str, JsonValue]
        if isinstance(request, Describe):
            value = profile.model_dump(mode="json")
        elif isinstance(request, Probe):
            value = {
                "ready": profile.probe_ready(
                    declaration=request.declaration, session_bound=request.session_bound
                )
            }
        elif isinstance(request, Session):
            value = {
                "session_id": request.session_id,
                "pins": profile.role_pins(request.role_header or ""),
            }
            if request.first_record is not None:
                rollout = profile.rollout
                value["spawn"] = (
                    None
                    if rollout is None
                    else rollout.spawn(request.first_record, request.session_id)
                )
        elif isinstance(request, Configure):
            value = request.projection(profile)
        elif isinstance(request, Normalize):
            value = request.projection(profile.telemetry)
        else:
            value = request.projection(profile)
        return cls(operation=request.operation, host_id=profile.host_id, value=value)

    def binds(self, request: HostRequest, profile: HostProfile) -> bool:
        """Validate the exact operation, admitted inputs and JSON scalar types."""
        expected = self.project(request, profile)
        return (
            self.host_id == expected.host_id
            and self.operation == expected.operation
            and json.dumps(self.model_dump(mode="json")["value"], sort_keys=True)
            == json.dumps(expected.model_dump(mode="json")["value"], sort_keys=True)
        )


def project_guarded_host(host: str, params: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """Project the installed provider's admitted request in the existing child."""
    request = HOST_REQUEST.validate_json(json.dumps(params["request"]))
    profile = HostProfile.model_validate_json(json.dumps(params["profile"]))
    if profile.host_id != host:
        raise ValueError("invalid native host profile")
    return HostReply.project(request, profile).model_dump(mode="json")
