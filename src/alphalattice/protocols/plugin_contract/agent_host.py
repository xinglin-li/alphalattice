"""Values a native host provider can receive and project through the plugin registry."""

from __future__ import annotations

import json
import re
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
    setup: HostSetupRules
    exporter_fields: tuple[tuple[ShortString, ShortString], ...]
    telemetry: HostTelemetry
    supports_wake: bool

    @staticmethod
    def probe_ready(*, declaration: bool, session_bound: bool) -> bool:
        """Admit readiness only when the Host observed a declaration and exact binding."""
        return declaration and session_bound

    def role_pins(self, header: str) -> dict[str, str]:
        """Project the provider's declared pin fields from an admitted role card."""
        lines = header.split("\n")
        if lines[0].strip() != "---" or "---" not in lines[1:]:
            return {}
        fields = {
            key.strip(): value.strip()
            for key, _, value in (row.partition(":") for row in lines[1 : lines.index("---", 1)])
        }
        return {
            key: fields[name]
            for key, name in (("role_model", self.role_model), ("role_effort", self.role_effort))
            if name in fields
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
            rules = profile.setup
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
                    profile.setup.render_role_tools(fields.roles, fields.installed, launcher)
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


class Wake(DomainModel):
    """Check wake support for the bound native session."""

    operation: Literal["wake"] = "wake"
    session_id: ShortString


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

    def binds(self, request: HostRequest, profile: HostProfile) -> bool:
        """Check the reply's host, operation and any directly bound observations."""
        if (self.host_id, self.operation) != (profile.host_id, request.operation):
            return False
        value: dict[str, JsonValue] = self.model_dump(mode="json")["value"]
        if isinstance(request, Describe):
            descriptor: dict[str, JsonValue] = profile.model_dump(mode="json")
            return value == descriptor
        if isinstance(request, Probe):
            ready = profile.probe_ready(
                declaration=request.declaration, session_bound=request.session_bound
            )
            return value.keys() == {"ready"} and value["ready"] is ready
        if isinstance(request, Session):
            return value == {
                "session_id": request.session_id,
                "pins": profile.role_pins(request.role_header or ""),
            }
        if isinstance(request, Configure):
            # Use JSON scalar types as well as values. For hook indices,
            # Python equality on its own would accept booleans as integers.
            return json.dumps(value, sort_keys=True) == json.dumps(
                request.projection(profile), sort_keys=True
            )
        if isinstance(request, Normalize):
            return value == request.projection(profile.telemetry)
        return value.keys() == {"supported"} and value["supported"] is profile.supports_wake
