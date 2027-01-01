"""Project-scoped native Session bindings and Host-read observations; never a research executor.

A binding names the agent Session a workspace serves. Native usage and explicit parent links
come from its exact conversation in the Host's telemetry catalog. Milestones publish snapshots
through the activity owner unless reading is OFF. The bounded Codex session-header reader
remains only for binding authorization; neither transcripts nor telemetry invent member claims.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tomllib
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any, Final, cast
from uuid import UUID

from alphalattice.capabilities.domain_contracts.environment import package_versions
from alphalattice.capabilities.domain_contracts.project_layout import (
    INSTALLATION_SETTING,
    installation,
    resolve_playpen_root,
)
from alphalattice.interface.local_application import cli_invocation
from alphalattice.interface.local_application.cli_contract import (
    agent_session,
    client_refusal,
    join,
    refusal_words,
    shell,
    worded,
)
from alphalattice.interface.local_application.failure_codes import (
    owner_failure_code,
    public_failure,
    safe_failure_code,
)
from alphalattice.interface.local_application.native_usage import (
    HOST_CODEX,
    ModelUsage,
    codex_thread_spawn,
    native_configuration,
    native_profile,
)
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.config import (
    AGENT_HOSTS,
    LEGACY_BINDING_APP,
    PROJECT_BINDING_FOLDER,
    agent_app,
    project_declared,
)
from alphalattice.kernel.config import (
    PROJECT_DECLARATION_NAME as PROJECT_DECLARATION_NAME,
)
from alphalattice.kernel.config import (
    PROJECT_DECLARATION_SCHEMA as PROJECT_DECLARATION_SCHEMA,
)
from alphalattice.kernel.config import current as process_config
from alphalattice.kernel.files import resolved_path
from alphalattice.kernel.identity import (
    blake3_filename,
    blake3_from_filename,
    blake3_hex,
    canonical_hash,
    identity_blake3,
    tagged_blake3,
)

if TYPE_CHECKING:
    from alphalattice.protocols.actor_execution.answers import AgentAnswerRecord
    from alphalattice.protocols.actor_execution.bundles import AgentBundleRecord
    from alphalattice.protocols.plugin_contract.agent_host import QueueTransport

CHILD_USAGE_BINDING_UNVERIFIED = "native_bridge.child_usage_binding_unverified"
type PublishUsage = Callable[[Sequence[dict[str, Any]]], Sequence[Mapping[str, Any]]]
"""Files readings of usage as one unit of the workspace's writer, answering each in its place."""


def command_readiness(command: list[str], *, timeout: int = 30) -> dict[str, Any]:
    """Probe a dependency's public command without installing or changing anything."""
    executable = shutil.which(command[0])
    result: dict[str, Any] = {"present": False, "command": executable, "reason": None}
    if executable is None:
        return {**result, "reason": "COMMAND_MISSING"}
    from alphalattice.capabilities.domain_contracts import spawn  # lazy: a probe starts a process

    try:
        completed = spawn.run(
            [executable, *command[1:]],
            process_kind="dependency_command_probe",
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {**result, "reason": "COMMAND_TIMED_OUT"}
    except OSError:
        return {**result, "reason": "COMMAND_START_FAILED"}
    result.update(
        present=completed.returncode == 0,
        reason=None if completed.returncode == 0 else "COMMAND_FAILED",
    )
    if result["present"] and command[1:] == ["--version"]:
        output = getattr(completed, "stdout", None) or b""
        text = output.decode("utf-8", errors="replace") if isinstance(output, bytes) else output
        version = re.search(r"(?<![\w.])(\d+\.\d+\.\d+(?:[-+][\w.-]+)?)(?![\w.])", text)
        result["version"] = None if version is None else version[1]
    return result


def codex_command(
    path: str | None = None,
    *,
    transport: QueueTransport | None = None,
    host: str = LEGACY_BINDING_APP,
) -> tuple[str | None, str]:
    """An admitted client executable, otherwise this process's PATH."""
    if transport is None:
        transport = native_profile(host).queue_transport
    offered = None if not path else Path(path)
    if (
        offered is not None
        and offered.is_absolute()
        and offered.is_file()
        and offered.name.lower() in transport.client_names
    ):
        return str(offered), "CLIENT_PATH"
    found = shutil.which(transport.executable)
    return (None if found is None else str(Path(found).absolute())), "HOST_PATH"


def codex_queue_readiness(
    path: str | None = None, *, host: str = LEGACY_BINDING_APP
) -> dict[str, Any]:
    """Whether this process can start the background queue the Host must deliver through."""
    transport = native_profile(host).queue_transport
    command, source = codex_command(path, transport=transport)
    return {
        **command_readiness([command or transport.executable, transport.verb, "--help"], timeout=5),
        "command_source": source,
    }


def first_line(stream: bytes | str | None) -> str | None:
    """A command's first non-empty output line, bounded, for a failure's own words.

    Args:
        stream: The command's captured output, as bytes or text.

    Returns:
        Its first non-empty line, at most 300 characters, or None.
    """
    text = stream.decode("utf-8", errors="replace") if isinstance(stream, bytes) else stream or ""
    line = next((item.strip() for item in text.splitlines() if item.strip()), None)
    return None if line is None else line[:300]


def codex_queue_reach(
    thread: str, path: str | None = None, *, scratch_root: Path, host: str = LEGACY_BINDING_APP
) -> dict[str, Any]:
    """Prove that Codex can read this exact thread in the Host's Codex home."""
    profile = native_profile(host)
    command, source = codex_command(path, transport=profile.queue_transport)
    result: dict[str, Any] = {
        "present": False,
        "command": command,
        "command_source": source,
        "reason": None,
    }
    if command is None:
        return {**result, "reason": "COMMAND_MISSING"}
    from alphalattice.capabilities.domain_contracts import spawn  # lazy: a probe starts a process

    reach = profile.queue_reach
    unreachable = {**result, "reason": "CODEX_UNREACHABLE"}
    if reach is None:
        return unreachable
    environment = process_config().child_environment()
    environment.pop("ALPHALATTICE_DATA_ROOT", None)
    try:
        codex_home = Path(
            environment.get(profile.home_variable) or Path.home() / profile.default_home
        ).resolve(strict=True)
        scratch_root = scratch_root.resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return unreachable
    if not codex_home.is_dir() or scratch_root.is_relative_to(codex_home):
        return unreachable

    try:
        # Inspection without --apply reads either rollout format. Its SQLite
        # and temporary files stay in workspace scratch even when the Host's
        # defaults point into the Codex home.
        with TemporaryDirectory(prefix=reach.scratch_prefix, dir=scratch_root) as scratch:
            for variable in reach.scratch_variables:
                environment[variable] = scratch
            done = spawn.run(
                [command, *reach.arguments(scratch, thread)],
                process_kind="codex_queue_reach_probe",
                env=environment,
                capture_output=True,
                timeout=30,
            )
    except subprocess.TimeoutExpired:
        return {**result, "reason": "COMMAND_TIMED_OUT"}
    except OSError:
        return {**result, "reason": "COMMAND_START_FAILED"}
    if done.returncode:
        return unreachable
    observed = reach.observes(done.stdout, thread)
    if observed is None:
        return unreachable
    if observed:
        return {**result, "present": True}
    return {**result, "reason": "CODEX_THREAD_NOT_FOUND"}


BINDING_NAME = "native-research.local.json"
BINDING_DIRECTORY = "native-research.local.d"
BINDING_RECORDS = 128
"""The bounded collection of exact host/Session bindings in one configured project."""
# Every bound the bridge applies is the contract of what it carries, so it never refuses what
# that contract admits nor passes what the Host then refuses under another word; the table
# beside its tests pins each against its contract.
SUBJECT_VALUE_CHARACTERS = 200
"""The longest value the Host's activity event holds in its subject: each id, role, locator
and reference the bridge carries is bounded by it where it enters."""
SUBJECT_KEYS = 16
"""The most keys the Host's activity event holds in its subject."""
CORRELATION_CHARACTERS = 128
"""The longest correlation id the event holds: the bound session's id is one."""
MESSAGE_KEPT_CHARACTERS = 500
"""What the Host keeps of an accepted deliverable's preview, its whitespace folded."""
TEXT_CHARACTERS = 512
"""The longest field a binding holds that is not carried: its host, reading and workspace."""
BINDING_BYTES = 8192
"""The longest binding file: the widest binding `session bind` writes fits it."""
BINDING_ROLES = 32
"""The most roles a binding names: the project's cards, each named by ``_ROLE_NAME``."""
PIN_CHARACTERS = 64
"""The longest model or effort a role card pins that the bridge carries."""
SPAWN_HOPS = 4
"""The most threads a Codex specialist's spawn chain climbs to reach the bound session: a
specialist's specialist and two more."""
# One producer identity per foreground host; the Team page shows the host as source
# information, never as authentication (the product philosophy, 2026-09-22).
HOSTS = tuple(AGENT_HOSTS)
USAGE_READINGS = ("READ", "OFF")
"""Whether the Host receives and reads this Session's numerical telemetry (AU): the
binding's ``usage``, ``READ`` when it names none."""
USAGE_MODEL_ROWS = 32
"""The most model rows a complete optional reading publishes; overflow publishes no rows."""
LEAD_ROLE = "research_lead"
_USAGE_COUNTS = (
    "responses",
    "input_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "output_tokens",
)
_ROLE_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


class NativeBridgeError(ValueError):
    """Only code-owned error text is allowed across the bridge boundary."""


def declares_product(folder: Path, host: str) -> bool:
    """Read the bounded configure-owned project declaration, never hook configuration."""
    configuration = native_configuration(host)
    try:
        return project_declared(folder, configuration, host)
    except ValueError:
        raise NativeBridgeError("native_bridge.configuration_path_invalid") from None


def session_project(start: Path, host: str | None) -> Path:
    """The agent project a session binds in, found up from where the binding runs.

    It is the nearest folder with this host's explicit configure-owned project declaration.
    Ordinary host settings and hook matchers do not identify a product project.

    Args:
        start: The directory the binding command runs in.
        host: ``codex`` or ``claude-code``; None, outside any agent session, for either.

    Returns:
        The project's folder.

    Raises:
        NativeBridgeError: ``native_bridge.project_declaration_missing`` when no parent declares it.
    """
    hosts = HOSTS if host is None else (host,)
    for folder in (start, *start.parents):
        if any(declares_product(folder, each) for each in hosts):
            return folder
    raise NativeBridgeError("native_bridge.project_declaration_missing")


def _text(value: object, bound: int = TEXT_CHARACTERS) -> str:
    if not isinstance(value, str) or not value or len(value) > bound:
        raise NativeBridgeError("native_bridge.binding_invalid")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise NativeBridgeError("native_bridge.binding_invalid")
    return value


@dataclass(frozen=True, slots=True)
class NativeResearchBinding:
    """Admitted native session, workspace, roles, and producer host."""

    session_id: str
    workspace: Path
    roles: tuple[str, ...]
    host: str = LEGACY_BINDING_APP
    usage: str = "READ"
    observation_started_at: datetime | None = None

    @classmethod
    def slot_path(cls, project: Path, session: tuple[str, str]) -> Path:
        """The exact owner slot; a host/Session is never a path supplied by a caller."""
        host, session_id = session
        if host not in HOSTS:
            raise NativeBridgeError("native_bridge.binding_invalid")
        _text(session_id, CORRELATION_CHARACTERS)
        key = tagged_blake3(identity_blake3(f"{host}\0{session_id}".encode()))
        return project / PROJECT_BINDING_FOLDER / BINDING_DIRECTORY / f"{blake3_filename(key)}.json"

    @classmethod
    def _read_path(cls, project: Path, path: Path) -> NativeResearchBinding | None:
        """Read one bounded regular owner record, rejecting links and aliases."""
        try:
            parents = (
                path,
                *(
                    parent
                    for parent in path.parents
                    if parent == project or parent.is_relative_to(project)
                ),
            )
            if any(
                parent.is_symlink() or (os.name == "nt" and parent.is_junction())
                for parent in parents
            ) or not resolved_path(path).is_relative_to(resolved_path(project)):
                raise NativeBridgeError("native_bridge.binding_path_invalid")
            if not stat.S_ISREG(path.stat().st_mode):
                raise NativeBridgeError("native_bridge.binding_path_invalid")
            with path.open("rb") as stream:
                data = stream.read(BINDING_BYTES + 1)
        except FileNotFoundError:
            return None
        except (OSError, RuntimeError):
            raise NativeBridgeError("native_bridge.binding_unreadable") from None
        if len(data) > BINDING_BYTES:
            raise NativeBridgeError("native_bridge.binding_invalid")
        try:
            value = json.loads(data)
        except (ValueError, RecursionError):
            raise NativeBridgeError("native_bridge.binding_invalid") from None
        binding = cls.from_document(value)
        if path.name != BINDING_NAME and path != cls.slot_path(
            project, (binding.host, binding.session_id)
        ):
            raise NativeBridgeError("native_bridge.binding_invalid")
        return binding

    @classmethod
    def binding_entries(
        cls, project: Path
    ) -> tuple[tuple[NativeResearchBinding, ...], tuple[dict[str, str], ...]]:
        """Enumerate owner records without making one bad item erase readable bindings.

        Diagnostics retain the bounded record key and typed code, never a guessed Session.
        Native session files are not discovered or read by this collection.
        """
        paths = [project / PROJECT_BINDING_FOLDER / BINDING_NAME]
        directory = project / PROJECT_BINDING_FOLDER / BINDING_DIRECTORY
        if directory.is_symlink() or (os.name == "nt" and directory.is_junction()):
            raise NativeBridgeError("native_bridge.binding_path_invalid")
        if directory.exists():
            if (
                not directory.is_dir()
                or directory.parent.is_symlink()
                or (os.name == "nt" and directory.parent.is_junction())
            ):
                raise NativeBridgeError("native_bridge.binding_path_invalid")
            try:
                children = list(islice(directory.iterdir(), BINDING_RECORDS + 1))
            except OSError:
                raise NativeBridgeError("native_bridge.binding_unreadable") from None
            if len(children) > BINDING_RECORDS:
                raise NativeBridgeError("native_bridge.binding_limit_exceeded")
            paths.extend(sorted(children))
        values: dict[tuple[str, str], NativeResearchBinding] = {}
        refusals: list[dict[str, str]] = []
        for path in paths:
            digest = blake3_from_filename(path.stem) if path.suffix == ".json" else None
            try:
                if path.name != BINDING_NAME and digest is None:
                    raise NativeBridgeError("native_bridge.binding_path_invalid")
                binding = cls._read_path(project, path)
                if binding is None:
                    continue
                key = (binding.host, binding.session_id)
                if key in values:
                    raise NativeBridgeError("native_bridge.binding_invalid")
                values[key] = binding
            except NativeBridgeError as error:
                refusals.append(
                    {
                        "binding_key": path.name if digest is not None else path.name[:72],
                        "failure_code": public_failure(error, "native_bridge.binding_invalid"),
                    }
                )
        if len(values) > BINDING_RECORDS:
            raise NativeBridgeError("native_bridge.binding_limit_exceeded")
        return tuple(values.values()), tuple(refusals)

    @classmethod
    def bindings(cls, project: Path) -> tuple[NativeResearchBinding, ...]:
        """The strict bounded collection; readers needing per-item refusals use entries."""
        bindings, refusals = cls.binding_entries(project)
        if refusals:
            raise NativeBridgeError(refusals[0]["failure_code"])
        return bindings

    @classmethod
    def read(
        cls, project: Path, *, session: tuple[str, str] | None = None
    ) -> NativeResearchBinding | None:
        """Read an exact host/Session; an omitted selector admits only one record.

        Args:
            project: The admitted project root.
            session: The real host/Session selector; no newest or first selection.

        Returns:
            The binding, or ``None`` when no binding file exists.

        Raises:
            NativeBridgeError: For an unsafe record or an ambiguous omitted selector.
        """
        if session is None:
            bindings = cls.bindings(project)
            if len(bindings) > 1:
                raise NativeBridgeError("native_bridge.binding_ambiguous")
            return bindings[0] if bindings else None
        binding = cls._read_path(project, cls.slot_path(project, session))
        try:
            legacy = cls._read_path(project, project / PROJECT_BINDING_FOLDER / BINDING_NAME)
        except NativeBridgeError:
            if binding is None:
                raise
            legacy = None
        if legacy is not None and (legacy.host, legacy.session_id) == session:
            if binding is not None:
                raise NativeBridgeError("native_bridge.binding_invalid")
            return legacy
        return binding

    def record_path(self, project: Path) -> Path:
        """The selected existing record; compatibility records are never migrated silently."""
        slot_path = self.slot_path(project, (self.host, self.session_id))
        if self._read_path(project, slot_path) == self:
            return slot_path
        legacy_path = project / PROJECT_BINDING_FOLDER / BINDING_NAME
        if self._read_path(project, legacy_path) != self:
            raise NativeBridgeError("native_bridge.binding_invalid")
        return legacy_path

    @classmethod
    def from_document(cls, value: Any) -> NativeResearchBinding:
        """Validate a binding document without trusting its declared fields.

        Args:
            value: The decoded binding document.

        Returns:
            A binding with admitted scalar fields and roles.

        Raises:
            NativeBridgeError: If required fields or scope values are invalid.
        """
        try:
            if not isinstance(value, dict):
                raise ValueError
            if set(value) - {"host", "usage", "observation_started_at"} != {
                "session_id",
                "workspace",
                "roles",
            }:
                raise ValueError
            host = _text(value.get("host", LEGACY_BINDING_APP))
            if host not in HOSTS:
                raise ValueError
            usage = _text(value.get("usage", "READ"))
            if usage not in USAGE_READINGS:
                raise ValueError
            checkpoint = value.get("observation_started_at")
            observed_at = None if checkpoint is None else datetime.fromisoformat(_text(checkpoint))
            if observed_at is not None and observed_at.utcoffset() is None:
                raise ValueError
            # The session's id is every event's correlation id, and a role a card's name; a
            # binding holding a longer one would deliver nothing.
            session_id = _text(value["session_id"], CORRELATION_CHARACTERS)
            workspace = Path(_text(value["workspace"]))
            roles = value["roles"]
            if not workspace.is_absolute() or not isinstance(roles, list) or not roles:
                raise ValueError
            admitted_roles = tuple(_text(role) for role in roles)
            if any(_ROLE_NAME.match(role) is None for role in admitted_roles):
                raise ValueError
            duplicated = len(set(admitted_roles)) != len(admitted_roles)
            if duplicated or len(admitted_roles) > BINDING_ROLES:
                raise ValueError
        except (ValueError, TypeError, KeyError):
            raise NativeBridgeError("native_bridge.binding_invalid") from None
        return cls(
            session_id=session_id,
            workspace=workspace,
            roles=admitted_roles,
            host=host,
            usage=usage,
            observation_started_at=observed_at,
        )

    @classmethod
    def find(
        cls, start: Path, *, session: tuple[str, str] | None = None
    ) -> tuple[Path, NativeResearchBinding] | None:
        """The nearest binding from a directory upward, as git finds its `.git`.

        A checkout is one such project; an installed agent project is another.

        Args:
            start: The directory a command runs in.
            session: The actual host/Session; exact binding precedes bounded ancestry.

        Returns:
            The project holding the nearest binding, with it; None when no folder up holds one.

        Raises:
            NativeBridgeError: If the nearest binding is unsafe, unreadable or invalid.
        """
        # The configure-owned declaration bounds the project; legacy records predate it.
        configured = None
        try:
            configured = session_project(start, None)
        except NativeBridgeError as error:
            if str(error) != "native_bridge.project_declaration_missing":
                raise
        if configured is not None and session is not None:
            try:
                host_project = session_project(start, session[0])
            except NativeBridgeError as error:
                if str(error) != "native_bridge.project_declaration_missing":
                    raise
                raise NativeBridgeError("native_bridge.project_mismatch") from None
            if host_project != configured:
                raise NativeBridgeError("native_bridge.project_mismatch")
        folders = (configured,) if configured is not None else (start, *start.parents)
        for folder in folders:
            path = folder / PROJECT_BINDING_FOLDER / BINDING_NAME
            directory = folder / PROJECT_BINDING_FOLDER / BINDING_DIRECTORY
            if path.is_symlink() or path.exists() or directory.is_symlink() or directory.exists():
                binding = cls.read(folder, session=session)
                if binding is not None:
                    return folder, binding
                if session is not None:
                    bindings = cls.bindings(folder)
                    # OFF is a privacy choice, not permission to discover this child's
                    # parent through another Session that happens to allow reading.
                    if any(each.usage == "OFF" for each in bindings):
                        return None
                    serving = [each for each in bindings if each.serves(session)]
                    if len(serving) > 1:
                        raise NativeBridgeError("native_bridge.binding_ambiguous")
                    if serving:
                        return folder, serving[0]
                    return None
        return None

    def serves(self, session: tuple[str, str]) -> bool:
        """Whether a command of this agent session works in this binding's workspace.

        The bound session's own commands do, and its own specialists': a Claude Code subagent
        carries its lead's session id, and a Codex specialist runs in a thread of its own whose
        rollout names the thread that spawned it (`codex_thread_spawn`), a chain that reaches
        the bound session within `SPAWN_HOPS`. No other session does, whatever its time.

        Args:
            session: The vendor and the session id the command's environment names.

        Returns:
            Whether the session is the bound one or one of its own specialists.
        """
        vendor, thread = session
        if vendor != self.host:
            return False
        if thread == self.session_id:
            return True
        if not agent_app(vendor).behavior.helper_sessions or self.usage == "OFF":
            return False
        for _hop in range(SPAWN_HOPS):
            spawn = codex_thread_spawn(thread, host=vendor)
            if spawn is None:
                return False
            if spawn.parent_thread_id == self.session_id:
                return True
            thread = spawn.parent_thread_id
        return False


def role_pin(project: Path, host: str, role: str) -> dict[str, str]:
    """The model and effort the project's role card pins, as the card writes them (AU).

    A Claude Code card may pin an alias (``sonnet``) that the host resolves; the reader of
    the pin compares it with the model the session file shows.

    Args:
        project: The project whose cards the host started the agent from.
        host: ``claude-code`` (``.claude/agents/<role>.md``) or ``codex``
            (``.codex/agents/<role>.toml``).
        role: The agent's role, a card's name.

    Returns:
        ``role_model`` and ``role_effort`` where the card names them.
    """
    if _ROLE_NAME.match(role) is None:
        return {}
    try:
        profile = native_profile(host)
        path = project / profile.roles / (role + profile.role_suffix)
        header = path.read_text("utf-8") if profile.setup else path.read_bytes().decode("utf-8")
        pins = profile.role_pins(header)
    except (OSError, ValueError, UnicodeError):
        return {}
    return {
        key: value
        for key, value in pins.items()
        if isinstance(value, str) and 0 < len(value) <= PIN_CHARACTERS and value.isprintable()
    }


def pin_differs(pins: dict[str, str], usage: ModelUsage) -> list[str]:
    """Which of a role card's pins one model's reading does not match (AU).

    A pinned id (``claude-sonnet-5-5``, ``gpt-6-luna``) must be the model that ran; an alias
    (``sonnet``) must name one of its parts, so an older model under an alias shows only as
    its id. A pinned effort must be every effort the agent ran at; ``inherit`` pins nothing.

    Args:
        pins: The role card's ``role_model`` and ``role_effort`` (`role_pin`).
        usage: One model's reading of the agent's session file.

    Returns:
        ``model`` and ``effort`` where the reading differs from the pin.
    """
    differs = []
    model = pins.get("role_model", "inherit")
    exact = "-" in model or any(char.isdigit() for char in model)
    if model != "inherit" and (
        usage.model != model if exact else model not in usage.model.split("-")
    ):
        differs.append("model")
    effort = pins.get("role_effort", "inherit")
    if effort != "inherit" and usage.efforts and set(usage.efforts) != {effort}:
        differs.append("effort")
    return differs


def _digest(event: object) -> str:
    return canonical_hash(event, ensure_ascii=False)


def _subject_bounded(subject: dict[str, str]) -> dict[str, str]:
    if any(
        not isinstance(v, str) or not 1 <= len(v) <= SUBJECT_VALUE_CHARACTERS
        for v in subject.values()
    ):
        raise NativeBridgeError("native_bridge.activity_subject_invalid")
    return subject


def _usage_content(
    binding: NativeResearchBinding, usage: dict[str, Any]
) -> tuple[str, str, dict[str, str]]:
    """One agent's counts for one model, with their actual source and latest record time."""
    if usage["session_id"] != binding.session_id or usage["host"] != binding.host:
        raise NativeBridgeError("native_bridge.event_scope_invalid")
    subject = {
        "native_session_id": usage["session_id"],
        "native_agent_id": usage["agent_id"],
        **(
            {"role": usage["role"]}
            if usage["role"] and usage.get("specialist_verified", True)
            else {}
        ),
        "native_host": usage["host"],
        "input_channel": AGENT_HOSTS[usage["host"]].usage_channel,
        "sample_time_kind": "LATEST_USAGE_RECORD_AT"
        if usage["last_at"] is not None
        else "NOT_OBSERVED",
        "model": usage["model"],
        **{name: str(usage[name]) for name in _USAGE_COUNTS},
    }
    if usage["efforts"]:
        subject["efforts"] = ",".join(usage["efforts"])
    # A member's own accepted messages (`reference`) are its proof, in the subject's last key.
    if "specialist_verified" in usage and not usage.get("reference"):
        subject["specialist_verified"] = str(usage["specialist_verified"]).lower()
        if usage["role"] and not usage["specialist_verified"]:
            subject["observed_role"] = usage["role"]
        if agent_app(usage["host"]).behavior.helper_sessions and usage["role"] in {None, "default"}:
            subject["spawned"] = "PLAIN_AGENT"  # its bundle's key names its role (`joined_members`)
    if usage["pin_differs"]:
        subject["pin_differs"] = ",".join(usage["pin_differs"])
    if usage["last_at"] is not None:
        subject["last_at"] = usage["last_at"]
    if usage.get("reference"):  # its thread and the messages it spoke there (`joined_members`)
        subject["reference"] = usage["reference"]
    if usage.get("first_at") and len(subject) < SUBJECT_KEYS:  # the thread's first event: its span
        subject["first_at"] = usage["first_at"]
    summary = (
        f"{usage['role'] or usage['agent_id']}: {usage['model']}, {usage['responses']} responses, "
        f"{usage['input_tokens']} input, {usage['cache_read_tokens']} cache-read, "
        f"{usage['cache_write_tokens']} cache-write and {usage['output_tokens']} output tokens "
        "so far, from the Host's native telemetry tables."
    )
    return "NATIVE_AGENT_USAGE", summary, _subject_bounded(subject)


def _accepted_content(
    binding: NativeResearchBinding, event: dict[str, Any]
) -> tuple[str, str, dict[str, str]]:
    """A product-accepted deliverable, filed under the lead's Session as a product fact."""
    if event["session_id"] != binding.session_id:
        raise NativeBridgeError("native_bridge.event_scope_invalid")
    subject = {
        "native_session_id": event["session_id"],
        "native_agent_id": event["agent_id"],
        "role": event["role"],
        "message_kind": "answer",
        "message_id": event["message_id"],
        "native_host": binding.host,
        "input_channel": "PRODUCT_ACCEPTED_ANSWER",
        "source_time_kind": event["source_time_kind"],
        "bundle_reference": event["bundle_reference"],
        "answer_reference": event["answer_reference"],
        "submitted_by": event["submitted_by"],
        "authorship_basis": "NOT_OBSERVED",
        "bundle_role": event["bundle_role"],
        "reference": event["reference"],
        "recipient_id": event["recipient_id"],
        "recipient_role": LEAD_ROLE,
    }
    return "NATIVE_COORDINATION_MESSAGE", event["message"], _subject_bounded(subject)


def joined_members(
    rows: Sequence[Mapping[str, Any]],
    *,
    agent: str = "agent_id",
    session: str = "agent_session",
    members: bool = False,
) -> tuple[dict[str, Any], ...]:
    """Host-accepted rows read under the member that submitted them; nothing stored changes.

    A Claude Code subagent's command declares only its lead's session, so the Host files what
    it submits under the lead. A usage reading whose member key the committee verified names
    what it spoke (``reference``: its thread, then each accepted message's id or review answer's
    reference). Each such message, and the rows answering it, read as that subagent's, the lead
    kept as ``declared_agent_id`` and ``declared_recipient_id``; every other row stays as filed.
    A row without ``recipient_role`` takes it as the protocol addresses it: a reply, from the
    row it answers; an issue, from the row that answers it. A usage reading that names no role
    takes the one its own agent spoke as under a bundle's key, never its agent's type.

    Args:
        rows: A goal's entries, or activity subjects with their own field names.
        agent: The field naming a row's agent.
        session: The field naming its Session.
        members: Whether to read members' rows under them, as the Team page does; a goal's
            record keeps each row's agent and recipient as declared, which its waiters compare,
            and gains only ``recipient_role``.

    Returns:
        The rows in order, as new mappings.
    """
    said: dict[tuple[Any, ...], set[Any]] = {}
    known: dict[tuple[Any, ...], Any] = {}
    for row in rows:
        lead, ref, own = row.get(session), str(row.get("reference") or ""), row.get("message_id")
        if members and row.get("model") and " " in ref:  # a verified member names messages
            thread, *ids = ref.split()
            for one in ids:
                said.setdefault((lead, row.get("role"), thread, one), set()).add(row.get(agent))
        if row.get("authorship_basis") == "HOST_ACCEPTED":
            known[lead, ref, own] = row.get("role")
            known[lead, ref, "reply", own] = row.get("reply_to")
            known.setdefault((lead, ref, "answered", row.get("reply_to")), row.get("role"))
            known[lead, ref, "accepted", row.get("answer_reference")] = row.get("reply_to")
    spoken: dict[tuple[Any, ...], set[Any]] = {}
    for row in rows:
        if row.get("authorship_basis") == "HOST_ACCEPTED" and row.get(agent) != row.get(session):
            spoken.setdefault((row.get(session), row.get(agent)), set()).add(row.get("role"))
    authors: dict[tuple[Any, ...], Any] = {}
    for (lead, role, thread, one), children in said.items():
        message = known.get((lead, thread, "accepted", one), one)  # an answer, by its acceptance
        if len(children) == 1 and known.get((lead, thread, message)) == role:
            authors[lead, thread, message] = authors[
                lead, thread, "by", known.get((lead, thread, "reply", message))
            ] = next(iter(children))
    return tuple(
        _joined(
            _as_spoken(row, spoken.get((row.get(session), row.get(agent)), set())),
            authors,
            known,
            agent,
            session,
        )
        for row in rows
    )


def _as_spoken(row: Mapping[str, Any], roles: set[Any]) -> Mapping[str, Any]:
    """A usage reading under the role its agent's bundle key proved, never the agent's type."""
    if not row.get("model") or row.get("role") or len(roles) != 1:
        return row
    return {**row, "role": next(iter(roles))}


def _joined(
    row: Mapping[str, Any],
    authors: Mapping[tuple[Any, ...], Any],
    known: Mapping[tuple[Any, ...], Any],
    agent: str,
    session: str,
) -> dict[str, Any]:
    lead, thread, reply = row.get(session), row.get("reference"), row.get("reply_to")
    if row.get("authorship_basis") != "HOST_ACCEPTED":
        return dict(row)
    own = row.get("message_id")
    issue = (lead, thread, "answered", own) if row.get("recipient_id") else ()
    to_role = row.get("recipient_role") or known.get((lead, thread, reply) if reply else issue)
    change = {"recipient_role": to_role} if to_role and "recipient_role" not in row else {}
    author = authors.get((lead, thread, own))
    to = authors.get((lead, thread, reply) if reply else (lead, thread, "by", own))
    if row.get(agent) == lead and author:
        change |= {agent: author, "declared_agent_id": lead}
    if row.get("recipient_id") == lead and to:
        change |= {"recipient_id": to, "declared_recipient_id": lead}
    return {**row, **change}


def _aware(value: object) -> str | None:
    """A recorded time the activity contract accepts, as written; None for any other."""
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return str(value) if parsed.utcoffset() is not None else None


def producer_scope(project: Path, binding: NativeResearchBinding) -> str:
    """Read this exact project's native producer scope, shared by writers and readers.

    Args:
        project: The admitted project whose observations are filed.
        binding: The exact native parent and served workspace.

    Returns:
        The existing stable producer scope without changing observation identity.
    """
    # The activity wire token admits 64 lowercase characters without punctuation for a tag.
    return blake3_hex(
        _digest([str(project.resolve()), binding.session_id, str(binding.workspace.resolve())])
    )


def observation_request(
    project: Path,
    binding: NativeResearchBinding,
    event: dict[str, Any],
    *,
    usage_goal_id: str | None = None,
) -> dict[str, object]:
    """Map one Host-read event to the activity contract, named by its own content.

    The sequence is the event's digest, so the same snapshot or accepted answer filed again
    is the same observation and nothing needs a stored counter. ``usage_goal_id`` is the
    Goal resolved by the Host, never a native file's claim.
    """
    if event["source"] == "product_accepted":
        kind, summary, subject = _accepted_content(binding, event)
        identity: list[object] = [kind, subject["native_agent_id"], subject["message_id"]]
        occurred_at = str(event["occurred_at"])
    elif event["source"] == "product_bound":
        goal_hash = event.get("goal_hash")
        kind, summary = MESSAGE_EVENT_KIND, BOUND_WORDS if goal_hash is None else GOAL_HELD_WORDS
        subject = _subject_bounded(
            {
                "native_session_id": binding.session_id,
                "native_agent_id": binding.session_id,
                "role": LEAD_ROLE,
                "message_kind": "session_bound",
                "message_id": "bound-"
                + blake3_hex(
                    _digest(
                        [
                            binding.host,
                            binding.session_id,
                            str(binding.workspace),
                            *([] if goal_hash is None else [goal_hash]),
                        ]
                    )
                )[:24],
                "native_host": binding.host,
                "input_channel": "PRODUCT_OPERATION",
                "source_time_kind": "BOUND_AT",
                # The goal the Session holds, as Team reads a lead's research question.
                **({} if goal_hash is None else {"reference": f"case:{goal_hash}"}),
            }
        )
        identity = [kind, subject["native_agent_id"], subject["message_id"]]
        occurred_at = str(event["occurred_at"])
    elif event["source"] == "native_usage":
        kind, summary, subject = _usage_content(binding, event["usage"])
        identity = [
            kind,
            event["usage"],
            None if usage_goal_id is None else str(UUID(usage_goal_id)),
        ]
        occurred_at = _aware(event["usage"]["last_at"]) or utc_now().isoformat()
    else:
        raise NativeBridgeError("native_bridge.event_source_invalid")
    if len(binding.session_id) > CORRELATION_CHARACTERS:
        raise NativeBridgeError("native_bridge.activity_correlation_invalid")
    return {
        "event_kind": kind,
        "producer_id": AGENT_HOSTS[binding.host].producer_id,
        "producer_session": producer_scope(project, binding),
        "producer_sequence": int(blake3_hex(_digest(identity))[:15], 16),
        "occurred_at": occurred_at,
        "summary": summary,
        "subject": subject,
        "correlation_ids": [binding.session_id],
    }


def file_observation(
    project: Path,
    binding: NativeResearchBinding,
    event: dict[str, Any],
    *,
    publish: Callable[[dict[str, Any]], dict[str, Any]],
    usage_goal_id: str | None = None,
    failure: str = "native_bridge.product_contract_unavailable",
) -> dict[str, object]:
    """File one Host-read event through the Host's own observation owner.

    A sequence the ledger already holds is this same event filed before, so it reads as
    filed; any other refusal is named, an owner's exception as ``failure``, and none stops
    research.
    """
    request = observation_request(project, binding, event, usage_goal_id=usage_goal_id)
    try:
        response = publish(request)
    except Exception as error:
        return {"status": "UNAVAILABLE", "reason": owner_failure_code(error) or failure}
    return _filing(response)


def _filing(response: Mapping[str, Any]) -> dict[str, object]:
    """What the observation owner's answer to one event says of its filing."""
    code = safe_failure_code(response.get("failure_code"))
    if response.get("status") in {"APPENDED", "REUSED_EXACT"} or (
        code == "observation.source_sequence_collision"
    ):
        return {
            "status": "DELIVERED",
            **{
                key: response[key]
                for key in ("observation_id", "goal_id")
                if isinstance(response.get(key), str)
            },
        }
    return {
        "status": "UNAVAILABLE",
        "reason": code or "native_bridge.product_contract_unavailable",
        **{
            key: response[key]
            for key in ("detail", "next_action")
            if isinstance(response.get(key), str)
        },
    }


MESSAGE_EVENT_KIND = "NATIVE_COORDINATION_MESSAGE"
BOUND_WORDS = (
    "The Host bound this session to the workspace at its first request; its usage is read when "
    "goals, answers and pages ask, and the workspace's reading switch governs it."
)
GOAL_HELD_WORDS = (
    "This session holds the goal its reference names; its requests and Tasks count toward it."
)


def file_bound_fact(
    project: Path,
    binding: NativeResearchBinding,
    *,
    at: datetime,
    publish: Callable[[dict[str, Any]], dict[str, Any]],
    goal_hash: str | None = None,
) -> dict[str, object]:
    """File one product fact: the Host bound this Session at its first request (AUTOBIND).

    It names the Session in Team and the Goal's Conversation from the first call, whether or
    not its usage file can be read yet. Filed again, it is the same observation. With
    `goal_hash` it names the goal the Session holds, which its Sessions row reads as its
    question.
    """
    event: dict[str, Any] = {"source": "product_bound", "occurred_at": at.isoformat()}
    if goal_hash is not None:
        event["goal_hash"] = goal_hash
    return file_observation(project, binding, event, publish=publish)


def deliver_accepted_answer(
    project: Path,
    binding: NativeResearchBinding,
    *,
    bundle: AgentBundleRecord,
    answer: AgentAnswerRecord,
    contribution: Mapping[str, object],
    task_id: str,
    admitted_at: datetime,
    publish: Callable[[dict[str, Any]], dict[str, Any]],
) -> dict[str, object] | None:
    """File one accepted deliverable as a product fact of the lead's Session.

    The lead submitted it; who among its children wrote it is not observed, and the record
    says so. This is a product record, never a native transcript; a failure to file it
    leaves the acceptance as it is.
    """
    from alphalattice.protocols.actor_execution.answers import (  # lazy: an accepted answer only
        AnswerVerdict,
    )

    if answer.verdict not in {AnswerVerdict.ACCEPTED, AnswerVerdict.DONE}:
        return None
    references: dict[str, object] = {
        "host": binding.host,
        "session_id": binding.session_id,
        "bundle_reference": bundle.record_hash,
        "answer_reference": answer.record_hash,
        "task_id": task_id,
    }

    def unavailable(reason: str, *missing: str) -> dict[str, object]:
        return {
            "status": "UNAVAILABLE",
            "reason": reason,
            "missing": list(missing),
            **(refusal_words(reason) or refusal_words("native_bridge.accepted_delivery_failed")),
            **references,
        }

    try:
        parts: list[str] = []

        def fields(value: object, path: str) -> None:
            if isinstance(value, Mapping):
                for name, child in value.items():
                    fields(child, f"{path}.{name}" if path else str(name))
            elif isinstance(value, (list, tuple)):
                for number, child in enumerate(value):
                    fields(child, f"{path}[{number}]")
            elif isinstance(value, str) and value.strip():
                parts.append(f"{path}: {value}")

        fields(contribution, "")
        preview = " ".join("; ".join(parts).split())
        drops = len(answer.problems) if answer.verdict is AnswerVerdict.DONE else 0
        dropped = f"; {drops} dropped" if drops else ""
        summary = f"Product accepted deliverable ({answer.verdict}{dropped}): {preview}"
        if len(summary) > MESSAGE_KEPT_CHARACTERS:
            summary = summary[: MESSAGE_KEPT_CHARACTERS - 1] + "…"
        identity = _digest([bundle.record_hash, answer.record_hash])
        event: dict[str, Any] = {
            "source": "product_accepted",
            "session_id": binding.session_id,
            "agent_id": binding.session_id,
            "role": LEAD_ROLE,
            "bundle_role": bundle.role,
            "message_id": "accepted-" + blake3_hex(identity)[:24],
            "message": summary,
            "reference": task_id,
            "bundle_reference": bundle.record_hash,
            "answer_reference": answer.record_hash,
            "submitted_by": binding.session_id,
            "recipient_id": binding.session_id,
            "occurred_at": (answer.accepted_at or admitted_at).isoformat(),
            "source_time_kind": "PRODUCT_ACCEPTED_AT"
            if answer.accepted_at is not None
            else "TASK_ADMISSION",
        }
        result = file_observation(
            project,
            binding,
            event,
            publish=publish,
            failure="native_bridge.accepted_delivery_failed",
        )
        if result.get("status") != "DELIVERED":
            return unavailable(
                str(result.get("reason") or "native_bridge.accepted_delivery_failed"),
                "accepted_answer_delivery",
            )
        return {**result, **references}
    except Exception:
        return unavailable("native_bridge.accepted_delivery_failed", "accepted_answer_delivery")


USAGE_UNIT: Final = 16
"""How many readings are filed in one hold of the workspace's writer, which a person's own write
waits for."""


def _usage_documents(
    project: Path,
    binding: NativeResearchBinding,
    member: dict[str, Any],
    rows: tuple[ModelUsage, ...],
    goal_id: str | None,
) -> list[dict[str, Any]]:
    """One agent's usage as the events that file it, one a model."""
    child, role = member["agent_id"] != binding.session_id, member["role"]
    pins = (
        role_pin(project, binding.host, role)
        if child and role is not None and role in binding.roles
        else {}
    )
    return [
        observation_request(
            project,
            binding,
            {
                "source": "native_usage",
                "usage": {
                    "session_id": binding.session_id,
                    "agent_id": member["agent_id"],
                    "role": role,
                    "host": binding.host,
                    **({"specialist_verified": member["specialist_verified"]} if child else {}),
                    **({"reference": member["reference"]} if "reference" in member else {}),
                    **asdict(row),
                    "pin_differs": pin_differs(pins, row) if child else [],
                },
            },
            usage_goal_id=goal_id,
        )
        for row in rows
    ]


def _file_usage(
    documents: Sequence[dict[str, Any]], publish: PublishUsage, filed: Collection[int]
) -> dict[int, dict[str, object]]:
    """What became of each reading, by its sequence. One `filed` before is not sent again: its
    sequence is the digest of its content and its goal, so it is the same observation."""
    answers: dict[int, dict[str, object]] = {}
    owed = []
    for document in documents:
        if document["producer_sequence"] in filed:
            answers[document["producer_sequence"]] = {"status": "DELIVERED"}
        else:
            owed.append(document)
    for at in range(0, len(owed), USAGE_UNIT):
        unit = owed[at : at + USAGE_UNIT]
        try:
            said = [_filing(response) for response in publish(unit)]
        except Exception as error:
            reason = owner_failure_code(error) or "native_bridge.product_contract_unavailable"
            said = [{"status": "UNAVAILABLE", "reason": reason}] * len(unit)
        answers.update(
            (document["producer_sequence"], one) for document, one in zip(unit, said, strict=True)
        )
    return answers


# A person's workspace switch for reading the bound Sessions' usage, beside the network's.
USAGE_CONTROL_PATH = Path("runtime") / "native-usage-reading.json"
_USAGE_CONTROL_SCHEMA = "native-usage-reading"
_USAGE_WORDS = {
    True: "The Host receives native telemetry and reads the exact bound conversations from its "
    "catalog at research milestones. It keeps attribution and numerical usage, never prompt or "
    "tool text, opt-in attributes or member keys.",
    False: "Usage reading is off: native ingest and reading are refused. Earlier readings stay.",
}


def usage_reading(workspace: Path) -> bool:
    """Whether the Host may read this workspace's bound Sessions' usage; on by default.

    A person turns it off on Settings. A record this owner did not write, or one it cannot
    read, reads as off: privacy fails closed.
    """
    try:
        record = json.loads((workspace / USAGE_CONTROL_PATH).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return True
    except (OSError, ValueError):
        return False
    return (
        isinstance(record, dict)
        and set(record) == {"schema", "version", "reading"}
        and record["schema"] == _USAGE_CONTROL_SCHEMA
        and record["version"] == 1
        and record["reading"] is True
    )


def usage_reading_answer(workspace: Path) -> dict[str, object]:
    """The switch's standing, what it means and the request that turns it the other way."""
    enabled = usage_reading(workspace)
    return {
        "status": "USAGE_READING",
        "usage_reading": "READ" if enabled else "OFF",
        "detail": _USAGE_WORDS[enabled],
        "next_requests": {
            "set": {"operation": "USAGE_READING_SET", "usage_reading_enabled": not enabled}
        },
    }


def set_usage_reading(workspace: Path, *, enabled: bool) -> dict[str, object]:
    """Atomically write a person's setting, then read it back."""
    from alphalattice.control.workspace_runtime.content_store import (  # lazy: usage write
        replace_shared_file,
    )

    path = workspace / USAGE_CONTROL_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_suffix(".json.tmp")
    staged.write_text(
        json.dumps({"schema": _USAGE_CONTROL_SCHEMA, "version": 1, "reading": enabled}), "utf-8"
    )
    replace_shared_file(staged, path)
    return usage_reading_answer(workspace)


def read_session_usage(
    project: Path,
    binding: NativeResearchBinding,
    *,
    workspace_id: str,
    publish: PublishUsage,
    filed: dict[tuple[str, str], frozenset[int]],
    goal_id: str | None = None,
) -> dict[str, object]:
    """File the exact bound conversation's numerical OTLP through the activity owner.

    `publish` files several readings as one unit and answers each in its place. `filed` holds
    what the Host filed at each Session's last reading, by its host and id, so that a reading
    that has not changed since costs the workspace's writer nothing.

    Native events are observations, never member authority. No native file is opened;
    absent exports and absent member-key evidence stay explicitly unmeasured. The
    committee's member identity is never inferred from native telemetry.
    The serving Host supplies its catalog workspace id explicitly on every read.
    """
    from alphalattice.foundation.data_layer.history import agent_telemetry  # lazy: Host log only
    from alphalattice.foundation.data_layer.telemetry import usage  # lazy: Host log only

    if binding.usage == "OFF" or not usage_reading(binding.workspace):
        return {"status": "SKIPPED", "reason": "native_bridge.usage_disabled"}
    rows = agent_telemetry(binding.host, binding.session_id, workspace_id=workspace_id)
    if not rows:
        return {"status": "UNAVAILABLE", "reason": "native_bridge.lead_usage_not_observed"}

    def identity(row: dict[str, Any]) -> str | None:
        return cast(str | None, row["agent_id"] or row["conversation_id"] or row["session_id"])

    agents = sorted({agent for row in rows if (agent := identity(row))})
    if not agents:
        return {"status": "UNAVAILABLE", "reason": CHILD_USAGE_BINDING_UNVERIFIED}
    participants: list[dict[str, Any]] = []
    documents: dict[str, list[dict[str, Any]]] = {}
    by_agent: dict[str | None, list[dict[str, Any]]] = {}
    for row in rows:
        by_agent.setdefault(identity(row), []).append(row)
    for agent in agents:
        own = by_agent[agent]
        reading = usage(own)
        child = agent != binding.session_id
        roles = {row["agent_role"] for row in own if row["agent_role"]}
        role = next(iter(roles)) if len(roles) == 1 else None
        member = {
            "agent_id": agent,
            "role": role if child else LEAD_ROLE,
            "specialist_verified": False,
        }
        prefix = "child" if child else "lead"
        if child and not any(row["parent_agent_id"] == binding.session_id for row in own):
            participants.append(
                {**member, "status": "UNAVAILABLE", "reason": CHILD_USAGE_BINDING_UNVERIFIED}
            )
            continue
        if reading["incomplete"] or not reading["models"]:
            participants.append(
                {
                    **member,
                    "status": "UNAVAILABLE",
                    "reason": f"native_bridge.{prefix}_usage_incomplete"
                    if reading["incomplete"]
                    else "native_bridge.lead_usage_not_observed",
                }
            )
            continue
        if len(reading["models"]) > USAGE_MODEL_ROWS:
            participants.append(
                {
                    **member,
                    "status": "UNAVAILABLE",
                    "reason": f"native_bridge.{prefix}_usage_read_failed",
                    "read_limit": "models",
                }
            )
            continue
        documents[agent] = _usage_documents(
            project,
            binding,
            member,
            tuple(ModelUsage(**model) for model in reading["models"]),
            goal_id,
        )
        participants.append({**member, "model_seconds": reading["model_seconds"]})
    key = (binding.host, binding.session_id)
    answers = _file_usage(
        [one for own in documents.values() for one in own], publish, filed.get(key, frozenset())
    )
    filed[key] = frozenset(at for at, said in answers.items() if said["status"] == "DELIVERED")
    for participant in participants:
        if (sent := documents.get(participant["agent_id"])) is not None:
            said = [answers[one["producer_sequence"]] for one in sent]
            refused = next((one for one in said if one["status"] != "DELIVERED"), None)
            participant.update(refused or {"status": "DELIVERED", "models": len(sent)})
    combined = usage(rows)
    failures = [member for member in participants if member["status"] != "DELIVERED"]
    return {
        "status": "DELIVERED"
        if not failures
        else "PARTIAL"
        if len(failures) < len(participants)
        else "UNAVAILABLE",
        "participants": participants,
        "source": "DUCKLAKE_OTLP",
        "model_seconds": combined["model_seconds"],
        "lineage": combined["lineage"],
        "member_claims": "UNMEASURED",
        **({"reason": failures[0]["reason"]} if failures else {}),
    }


def readiness(
    project: Path, binding: NativeResearchBinding | None, host: str | None = None
) -> dict[str, Any]:
    """Whether this project's Session binding is usable for research.

    It reads only the project declaration and the supplied exact binding; no native file,
    hook definition or host trust.

    Args:
        project: The agent project.
        binding: The caller's exact binding, when bound.
        host: The unbound caller's host, from its session; its declaration is the one read.

    Returns:
        ``READY``, or ``REFUSED`` naming what is missing; research never waits on it.
    """
    host = binding.host if binding is not None else agent_app(host).host_id
    missing: list[str] = []
    failure: str | None = None
    try:
        declared = session_project(project, host)
        if resolved_path(declared) != resolved_path(project):
            raise ValueError("native_bridge.project_mismatch")
    except (OSError, ValueError) as error:
        missing.append("project_declaration")
        failure = (
            str(error)
            if isinstance(error, ValueError)
            else "native_bridge.configuration_path_invalid"
        )
    if binding is None:
        missing.append("native_session_binding")
        failure = failure or "native_bridge.not_bound"
    ready = not missing
    return {
        "status": "READY" if ready else "REFUSED",
        "failure_code": failure,
        "host": host,
        "session_id": None if binding is None else binding.session_id,
        "missing": missing,
        "research_nonblocking": True,
    }


WORKBENCH_BUILD: Final = "uv run python scripts/build_local_web_ui.py --product"
"""The documented Workbench build: serve refuses a checkout's stale build (assets_stale)."""
TOOL_INSTALL: Final = (
    "uv sync --locked --all-extras",
    WORKBENCH_BUILD,
    "uv export --locked --all-extras --no-dev --no-emit-project --no-hashes "
    "--output-file .venv/alphalattice-runtime-requirements.txt",
    'uv run python -c "from pathlib import Path; '
    "from scripts.release.wheel_build import runtime_overrides; "
    "Path('.venv/alphalattice-runtime-overrides.txt').write_bytes(runtime_overrides().encode())\"",
    "uv tool install --python 3.14 --editable . --with-requirements "
    ".venv/alphalattice-runtime-requirements.txt --constraints "
    ".venv/alphalattice-runtime-requirements.txt "
    "--overrides .venv/alphalattice-runtime-overrides.txt",
)
"""The documented tool install (operating.md), run from the checkout root."""
WHEEL_INSTALL: Final = (
    'python -c "from zipfile import ZipFile; from pathlib import Path; '
    "wheel = ZipFile('alphalattice-{version}-py3-none-any.whl'); "
    "Path('alphalattice-runtime-requirements.txt').write_bytes(wheel.read("
    "'alphalattice/_runtime/config/release/runtime-requirements.txt')); "
    "Path('alphalattice-runtime-overrides.txt').write_bytes(wheel.read("
    "'alphalattice/_runtime/config/release/runtime-overrides.txt'))\"",
    "uv tool install --python 3.14 ./alphalattice-{version}-py3-none-any.whl "
    "--with-requirements alphalattice-runtime-requirements.txt "
    "--constraints alphalattice-runtime-requirements.txt "
    "--overrides alphalattice-runtime-overrides.txt",
)
"""The documented wheel install (operating.md), run where the release wheel is."""
OFF_PATH: Final = "setup.tool.command"


def tool_setup() -> dict[str, Any]:
    """Only an absent launcher needs installation; an off-PATH launcher remains executable. It is
    the tool a specialist's shell and permission name, never the program that happens to run."""
    prefix = cli_invocation.command_prefix(tool=True)
    if shutil.which(prefix[0], path=fresh_path()) is not None:
        return {
            "present": True,
            "command_prefix": list(prefix),
            "words": str(worded(OFF_PATH)),
        }
    if not (resolve_playpen_root(Path(__file__)) / "pyproject.toml").is_file():
        version = package_versions(["alphalattice"])[0][1]
        commands = [line.format(version=version) for line in WHEEL_INSTALL]
        return {
            "present": False,
            "who_decides": "AGENT",
            "commands": commands,
            "words": str(worded(OFF_PATH)),
        }
    return {
        "present": False,
        "who_decides": "AGENT",
        "commands": [
            join(
                [
                    sys.executable,
                    "-m",
                    "alphalattice.interface.local_application.native_setup",
                    "install-tool",
                ],
                shell(),
            )
        ],
        "includes_workbench_build": True,
        "words": str(worded(OFF_PATH)),
    }


def fresh_path() -> str | None:
    """The command's shell PATH as a fresh shell has it, for the bare-command check.

    `uv run` puts its environment's folder first, whose checkout command no specialist's own
    shell reaches. A forwarded command reads its caller's shell, never the Host's.

    Returns:
        PATH without that folder under `uv run`; otherwise PATH as it is (None: this process's).
    """
    caller = cli_invocation.environment()
    venv = caller.get("VIRTUAL_ENV")
    if venv is None or "UV_RUN_RECURSION_DEPTH" not in caller:
        return cli_invocation.search_path()
    own = {Path(venv) / "Scripts", Path(venv) / "bin"}
    parts = caller.get("PATH", "").split(os.pathsep)
    return os.pathsep.join(part for part in parts if part and Path(part) not in own)


TRUST_STEP: Final = "native_bridge.codex_project_untrusted"
MARKED_UNTRUSTED: Final = "native_bridge.codex_project_marked_untrusted"
CONFIG_UNREADABLE: Final = "native_bridge.codex_config_unreadable"
CodexLayer = tuple[Path, dict[str, Any]]


def codex_system_config(environ: Mapping[str, str]) -> Path:
    """Codex's system configuration file, the layer below the person's own.

    Args:
        environ: The environment; on Windows its `ProgramData` names the folder.

    Returns:
        `/etc/codex/config.toml`, or on Windows `OpenAI/Codex/config.toml` under `ProgramData`.
    """
    rules = native_profile(HOST_CODEX).toml_setup
    if os.name == "nt":
        program_data = next(
            (
                value
                for name, value in environ.items()
                if name.upper() == rules.windows_system_variable
            ),
            "",
        )
        relative: str = rules.windows_system_config
        return Path(program_data or rules.windows_system_home) / relative
    return Path(rules.system_config)


def _codex_layers(environ: Mapping[str, str]) -> tuple[list[CodexLayer], Path, Path | None]:
    """Codex's system then user configuration, each read as TOML; a missing file is no layer.

    Returns:
        Each layer with its path, lowest first; the user configuration's path; the first
        unreadable one's.
    """
    profile = native_profile(HOST_CODEX)
    user = (
        Path(environ.get(profile.home_variable) or Path.home() / profile.default_home)
        / Path(profile.configuration).name
    )
    layers: list[CodexLayer] = []
    for path in (p for p in (codex_system_config(environ), user) if p.exists()):
        try:
            with path.open("rb") as stream:
                layers.append((path, tomllib.load(stream)))
        except (OSError, tomllib.TOMLDecodeError):
            return layers, user, path
    return layers, user, None


def _codex_root(project: Path, layers: list[CodexLayer]) -> tuple[Path | None, Path | None]:
    """The nearest folder up holding a `project_root_markers` entry (`.git` unless set).

    A malformed setting gives no root and the layer that holds it.
    """
    rules = native_profile(HOST_CODEX).toml_setup
    held, markers = next(
        (
            (p, c[rules.root_markers_key])
            for p, c in reversed(layers)
            if rules.root_markers_key in c
        ),
        (None, [rules.default_root_marker]),
    )
    if not isinstance(markers, list) or not all(isinstance(m, str) for m in markers):
        return None, held
    here = project.resolve()
    found = (c for c in (here, *here.parents) if any((c / m).exists() for m in markers))
    return next(found, here), None


def _codex_trust_level(layers: list[CodexLayer], root: Path) -> tuple[str | None, Path | None]:
    """The highest layer's `trust_level` for the root, with the layer that holds it.

    The key is the root's exact path, or on Windows its case-folded form.
    """
    rules = native_profile(HOST_CODEX).toml_setup
    folded = os.path.normcase(str(root))
    for path, layer in reversed(layers):
        projects = layer.get(rules.projects_key)
        for key, entry in projects.items() if isinstance(projects, dict) else ():
            matches = key == str(root) or (
                os.name == "nt" and os.path.normcase(resolved_path(key)) == folded
            )
            if matches and isinstance(entry, dict) and isinstance(entry.get(rules.trust_key), str):
                return str(entry[rules.trust_key]), path
    return None, None


def _trust_words(message: str, **values: str) -> str:
    """The message's words with each `{name}` replaced by its value."""
    words = str(worded(message))
    for name, value in values.items():
        words = words.replace("{" + name + "}", value)
    return words


def codex_project_trust(project: Path, environ: Mapping[str, str]) -> dict[str, Any]:
    """Whether Codex loads this project's own configuration, read as Codex documents it.

    Codex loads a project's `.codex/config.toml`, and with it AlphaLattice's specialists, only
    when its configuration marks the project root `trusted`. The setting is the person's; this
    only reads it.

    Args:
        project: Where the Codex session runs.
        environ: The environment naming `CODEX_HOME`, and on Windows `ProgramData`.

    Returns:
        `present` True when trusted; False with the person's one step; None (unknown) when a
        configuration cannot be read, with words naming its path. A marked entry names the
        layer that holds it; no entry names the user configuration, where the step records it.
    """
    layers, user, unreadable = _codex_layers(environ)
    root, malformed = (None, unreadable) if unreadable else _codex_root(project, layers)
    if root is None:
        config = str(unreadable or malformed)
        return {
            "present": None,
            "reason": "CODEX_CONFIG_UNREADABLE",
            "config": config,
            "words": _trust_words(CONFIG_UNREADABLE, config=config),
        }
    level, held = _codex_trust_level(layers, root)
    rules = native_profile(HOST_CODEX).toml_setup
    if level == rules.trust_levels[0]:
        return {"present": True, "project_root": str(root)}
    command = join(
        [str(root) if word == "{project}" else word for word in rules.trust_command], shell()
    )
    marked = level == rules.trust_levels[1]
    config = str(held if marked and held else user)
    message = MARKED_UNTRUSTED if marked else TRUST_STEP
    return {
        "present": False,
        "who_decides": "PERSON",
        "project_root": str(root),
        "trust_level": level,
        "config": config,
        "commands": [] if marked else [command],
        "words": _trust_words(message, root=str(root), config=config, command=command),
    }


AgentSetupRead = Callable[[Path], dict[str, dict[str, Any]]]


def session_setup(
    project: Path, session: tuple[str, str] | None, read_setup: AgentSetupRead
) -> dict[str, Any]:
    """An agent Session's setup: its binding preflight, and the command and runtime it lacks.

    Outside a Session there is no binding to check. What the agent fills before a first use opens
    comes from `agent_setup`, the doctor's source too. A release shows its launcher decision.
    """
    answer: dict[str, Any] = {"status": "NO_AGENT_SESSION"}
    if session is not None:
        try:
            binding = NativeResearchBinding.read(project, session=session)
        except (OSError, ValueError):
            binding = None
        answer = attachment_preflight(project, binding, session[0])
    answer.update(
        {
            key: item
            for key, item in read_setup(project).items()
            if item["present"] is False
            or (key == "installed_leg" and item.get("scope") == RELEASE_FOLDER)
        }
    )
    return answer


def attachment_preflight(
    project: Path, binding: NativeResearchBinding | None = None, host: str | None = None
) -> dict[str, Any]:
    """Read the binding's readiness (an unbound caller's own host's) and the way forward."""
    result = readiness(project, binding, host)
    missing = result.get("failure_code") == "native_bridge.project_declaration_missing"
    return {
        **result,
        **(refusal_words(result["failure_code"]) if result.get("failure_code") else {}),
        **({"commands": declaration_setup(project, result["host"])} if missing else {}),
        **(
            {"detail": "The Session binding is ready for research."}
            if not result.get("failure_code")
            else {}
        ),
    }


def declaration_setup(project: Path, host: str) -> list[str]:
    """What a missing project declaration needs, in order and ready to run.

    Args:
        project: The agent project to configure.
        host: The host whose declaration is missing.

    Returns:
        This host's configure of the project, with the product's own interpreter, then a Host
        serving the workspace (the bind is sent to one; one already serving answers so), then
        the bind run from it.
    """
    checkout = resolve_playpen_root(Path(__file__))
    python = checkout / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python = python if (checkout / "pyproject.toml").is_file() else Path(sys.executable)
    module = "alphalattice.interface.local_application.native_setup"
    configure = [str(python), "-m", module, "--project", str(project), "configure", "--host", host]
    named = [*cli_invocation.command_prefix(), "--workspace", "<dir>"]
    serve, bind = [*named, "serve", "--no-browser", "--detach"], [*named, "session", "bind"]
    return [join(configure, shell()), join(serve, shell()), join(bind, shell())]


AUTOBIND_ROOT = Path("runtime") / "native-sessions"
"""Where the Host keeps the bindings it makes itself, inside the workspace (AUTOBIND)."""


def autobind_root(workspace: Path) -> Path:
    """The workspace's own binding folder, read like a project's."""
    return workspace / AUTOBIND_ROOT


_NOTICE_CODES = {
    "BOUND_IN_WORKSPACE": "native_bridge.bound_in_workspace",
    "NOT_BOUND": "native_bridge.session_not_bound",
}


def binding_notice(status: str, cause: str | None = None) -> dict[str, Any]:
    """The disclosed binding: its status, its words and the cause's code. One in the workspace's
    own folder is a fact and orders nothing; a Session not bound is told its way out."""
    code = _NOTICE_CODES[status]
    said = refusal_words(code) or {"detail": str(worded(code))}
    return {"status": status, **({"cause": cause} if cause else {}), **said}


def session_binding(
    project: Path | None, workspace: Path | None, session: tuple[str, str] | None
) -> tuple[Path, NativeResearchBinding] | None:
    """This Session's binding, the one reader every client-side caller shares.

    The nearest up from the project, else the one the Host kept in the workspace's own folder
    (AUTOBIND).

    Args:
        project: Where to look up from, if anywhere.
        workspace: The workspace whose own folder may hold it.
        session: The host and Session, if the command runs in one.

    Returns:
        The folder and binding, or None.
    """
    if session is None:
        return None
    if project is not None:
        try:
            found = NativeResearchBinding.find(project, session=session)
        except NativeBridgeError as error:
            if str(error) != "native_bridge.project_mismatch":
                raise
            found = None
        if found is not None:
            return found
    if workspace is None:
        return None
    root = autobind_root(workspace)
    held = next((b for b in NativeResearchBinding.bindings(root) if b.serves(session)), None)
    return None if held is None else (root, held)


SETUP_GATE: Final = ("installed_leg", "retrieval_runtime")
"""The setup a first use opens nothing without: the specialists' command and runtime."""
RELEASE_FOLDER: Final = "RELEASE_FOLDER"
"""The setup scope that reports missing items without offering an installation."""


def setup_missing_words() -> str:
    """The first use's setup refusal in the command's language, naming the caller's installation:
    a checkout, a uvx run or an installed release. A forwarded command names its caller's
    (`INSTALLATION_SETTING`), which may differ from the serving Host's; a local one, this
    process's (`project_layout.installation`)."""
    named = cli_invocation.environment().get(INSTALLATION_SETTING)
    kind = named if named in {"checkout", "uvx", "wheel"} else installation()
    return str(worded(f"first_use.setup_missing.{kind}"))


def first_use_setup(
    workspace: Path, read_setup: AgentSetupRead
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """This agent Session's setup and, while an item it fills is missing, the first use's refusal.

    Fail fast: each missing item is named with its commands, under `missing` only (never an
    offered command a walk would run), and nothing opens until the same command runs again.
    """
    caller = cli_invocation.environment()  # a forwarded command's own, not the Host's
    setup = setup_reading(cli_invocation.cwd(), workspace, agent_session(caller), read_setup)
    missing = {k: setup[k] for k in SETUP_GATE if (setup.get(k) or {}).get("present") is False}
    if not missing:
        return setup, None
    code = "local_client.first_use_setup_missing"
    words = (
        refusal_words(code)
        if any(item.get("scope") == RELEASE_FOLDER for item in missing.values())
        else {"detail": setup_missing_words(), "next_action": client_refusal(code).next_action}
    )
    return setup, {"status": "REFUSED", "failure_code": code, **words, "missing": missing}


def setup_reading(
    project: Path, workspace: Path, session: tuple[str, str] | None, read_setup: AgentSetupRead
) -> dict[str, Any]:
    """An agent Session's setup (`session_setup`).

    A Session the Host bound in the workspace's own folder reads that binding's notice, not a
    missing project binding.
    """
    answer = session_setup(project, session, read_setup)
    if session is None or not (failure := answer.get("failure_code")):
        return answer
    if session_binding(None, workspace, session):
        notice = binding_notice("BOUND_IN_WORKSPACE")
    elif (
        agent_app(session[0]).behavior.workspace_binding
        and failure == "native_bridge.project_declaration_missing"
    ):
        notice = first_request_binding()
    else:
        return answer
    kept = {k: v for k, v in answer.items() if k in SETUP_GATE}
    return {**notice, **kept, "session_binding": notice}


def first_request_binding() -> dict[str, str]:
    """A Codex Session whose project holds no declaration (its sandbox protects `.codex`): the
    served Host binds it in the workspace on its first research request, so its one step is
    research naming its workspace. The configure, detached serve and bind its sandbox refuses are
    not offered; the 12-14 Luna lead ran each and met each refusal on both days."""
    return {
        "status": "BIND_ON_FIRST_RESEARCH_REQUEST",
        "detail": str(worded("native_bridge.bind_on_first_research_request")),
    }


def codex_preflight(preflight: dict[str, Any]) -> dict[str, Any]:
    """A Codex Session's preflight (`attachment_preflight`): with no project declaration, the
    `first_request_binding` notice in place of the refusal and its setup steps, so no reader
    counts the refusal it replaces; any other failure keeps its own refusal."""
    if preflight.get("failure_code") != "native_bridge.project_declaration_missing":
        return preflight
    refusal = {"failure_code", "commands", "next_action", "detail"}
    kept = {k: v for k, v in preflight.items() if k not in refusal}
    return {**kept, **first_request_binding()}
