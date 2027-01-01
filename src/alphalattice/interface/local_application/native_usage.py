"""Bounded Codex session-header authorization, and the usage publication value type.

Only the first session_meta record is read for native binding authorization, and the list of
the session's own tools, written before its first message, for how it starts an agent. Numerical
usage, model time and observed agent lineage now come from the Host's telemetry catalog;
no conversation body, token record or member-key command is read here.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from alphalattice.kernel.config import LEGACY_BINDING_APP, TERMINAL_REVIEW_APP
from alphalattice.kernel.config import current as process_config

if TYPE_CHECKING:
    from alphalattice.protocols.plugin_contract.agent_host import HostProfile

HOST_CLAUDE_CODE = TERMINAL_REVIEW_APP
HOST_CODEX = LEGACY_BINDING_APP
FIRST_RECORD_BYTES = 1_048_576
OPENING_RECORDS = 8
TURN_RECORDS = 16
"""The records a session writes before its first message: its header, its turn, its tools."""


type NativeHostProfileReader = Callable[[str], HostProfile]


_NATIVE_HOSTS: ContextVar[NativeHostProfileReader | None] = ContextVar("native_hosts", default=None)
_PROCESS_HOSTS: dict[str, NativeHostProfileReader] = {}
"""The process's one default reader, installed by the plugin registry, its owner."""


def install_native_hosts(reader: NativeHostProfileReader) -> None:
    """Make the plugin registry's built-in reader the process's default.

    A ContextVar does not reach a thread started outside a scope, so every reader outside
    one (a Host request, background or update thread, a CLI call) reads this default.
    """
    _PROCESS_HOSTS["default"] = reader


@contextmanager
def native_host_scope(reader: NativeHostProfileReader) -> Iterator[None]:
    """Bind a composed native host profile reader over the process default for one request."""
    token = _NATIVE_HOSTS.set(reader)
    try:
        yield
    finally:
        _NATIVE_HOSTS.reset(token)


def native_profile(host: str) -> HostProfile:
    """Read the verified profile from the request scope or the process default."""
    reader = _NATIVE_HOSTS.get() or _PROCESS_HOSTS.get("default")
    if reader is None:
        raise ValueError("native_bridge.configuration_path_invalid")
    return reader(host)


def claude_profile() -> HostProfile:
    """Read the Claude Code descriptor held by the entry or Host."""
    return native_profile(HOST_CLAUDE_CODE)


def native_configuration(host: str) -> str:
    """The declaration path relative to an admitted native project."""
    configuration: str = native_profile(host).configuration
    return configuration


@dataclass(frozen=True, slots=True)
class ModelUsage:
    """One model's numerical response observations, summed."""

    model: str
    efforts: tuple[str, ...]
    responses: int
    input_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    output_tokens: int
    first_at: str | None
    last_at: str | None


def session_root(
    host: str, environ: Mapping[str, str] | None = None, *, home: str | Path | None = None
) -> Path:
    """Where the host keeps its session files: the only place the reader opens one.

    Args:
        host: ``claude-code`` or ``codex``.
        environ: The environment whose home applies; this process's own when None.
        home: An explicitly owned home, taking precedence over the environment.

    Returns:
        The root directory; Claude Code honours ``CLAUDE_CONFIG_DIR`` and Codex ``CODEX_HOME``.
    """
    profile = native_profile(host)
    return _native_home(profile, environ, home) / (profile.session_directory or "")


def _native_home(
    profile: HostProfile, environ: Mapping[str, str] | None, home: str | Path | None
) -> Path:
    if not home:
        environ = process_config().public if environ is None else environ
        named = environ.get(profile.home_variable) if profile.home_variable else None
        home = named or Path.home() / (profile.default_home or "")
    return home if isinstance(home, Path) else Path(home)


def admitted_session_file(
    path: object,
    *,
    stem: str,
    root: Path,
) -> Path | None:
    """The session file a hook named, when it is that host's file of that session or agent.

    Args:
        path: The path the hook's payload carried.
        stem: The file name the session or agent id gives it, without ``.jsonl``.
        root: The already selected native session root that owns this file.

    Returns:
        The resolved file, or ``None`` for another name, a link, a path outside the root or
        anything that is not a file.
    """
    if not isinstance(path, str) or not path:
        return None
    candidate = Path(path)
    if candidate.name != f"{stem}.jsonl":
        return None
    try:
        if not candidate.is_absolute() or candidate.is_symlink():
            return None
        resolved = candidate.resolve()
        root = root.resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    return resolved if resolved.is_relative_to(root) and resolved.is_file() else None


def codex_session_file(thread_id: str, *, home: str | Path | None = None) -> Path | None:
    """The newest admitted rollout of the exact thread in the owned native home."""
    return _rollout_file(thread_id, native_profile(HOST_CODEX), home)


def _rollout_file(thread_id: str, profile: HostProfile, home: str | Path | None) -> Path | None:
    rollout = profile.rollout
    if (
        rollout is None
        or not 0 < len(thread_id) <= 128
        or not all(c.isalnum() or c == "-" for c in thread_id)
    ):
        return None
    root = _native_home(profile, None, home) / (profile.session_directory or "")
    files = sorted(root.glob(f"{rollout.layout}{thread_id}.jsonl"))
    if not files:
        return None
    return admitted_session_file(str(files[-1]), stem=files[-1].stem, root=root)


@dataclass(frozen=True, slots=True)
class ThreadSpawn:
    """A child's recorded direct parent and role."""

    parent_thread_id: str
    agent_role: str | None


def codex_thread_spawn(
    thread_id: str, *, home: str | Path | None = None, host: str = LEGACY_BINDING_APP
) -> ThreadSpawn | None:
    """Which thread spawned a Codex thread, as the thread's own rollout first records it.

    Codex opens each rollout with its ``session_meta``; a native subagent's names
    ``source.subagent.thread_spawn``. Only that first record is read, up to
    `FIRST_RECORD_BYTES`, and only ``parent_thread_id`` and ``agent_role`` leave it. The
    rest of the record is discarded and every turn after it is never read (LAWS OP14).

    Args:
        thread_id: The thread, by the id its rollout's name ends with.
        home: The same owned home used for session discovery and admission.

    Returns:
        Its spawn; None for a thread with no rollout, one no thread spawned, or a first record
        past the bound, of another thread or of another shape.
    """
    profile = native_profile(host)
    rollout = profile.rollout
    if rollout is None:
        return None
    path = _rollout_file(thread_id, profile, home)
    if path is None:
        return None
    try:
        with path.open("rb") as stream:
            first = stream.readline(FIRST_RECORD_BYTES + 1)
    except OSError:
        return None
    if len(first) > FIRST_RECORD_BYTES:
        return None
    spawn = rollout.spawn(first, thread_id)
    if spawn is None or (parent := spawn["parent_thread_id"]) is None:
        return None
    return ThreadSpawn(parent_thread_id=parent, agent_role=spawn["agent_role"])


@dataclass(frozen=True, slots=True)
class SpawnTool:
    """How a session starts an agent: its own tool's words, and the arguments it takes."""

    words: str
    arguments: frozenset[str]
    host: str = LEGACY_BINDING_APP
    name: str = "spawn_agent"

    def lists(self, role: str) -> bool:
        """Whether the tool names this role among those it can start."""
        return re.search(rf"\b{re.escape(role)}\b", self.words) is not None


def _opening(
    thread_id: str, count: int, home: str | Path | None, profile: HostProfile
) -> Iterator[bytes]:
    """A session's first records, at most `count`, up to one past `FIRST_RECORD_BYTES`."""
    path = _rollout_file(thread_id, profile, home)
    if path is None:
        return
    with suppress(OSError), path.open("rb") as stream:
        for _ in range(count):
            record = stream.readline(FIRST_RECORD_BYTES + 1)
            if not record or len(record) > FIRST_RECORD_BYTES:
                return
            yield record


def codex_spawn_tool(
    thread_id: str, *, home: str | Path | None = None, host: str = LEGACY_BINDING_APP
) -> SpawnTool | None:
    """The subagent tool a Codex session was given, as its own rollout lists it.

    Codex writes the tools it offers before the first message. The read stops there: at most
    `OPENING_RECORDS` records, each within `FIRST_RECORD_BYTES`, and only this tool leaves it.

    Args:
        thread_id: The session, by the id its rollout's name ends with.
        home: The same owned home used for session discovery and admission.

    Returns:
        The tool; None where the session has no rollout, lists no tools or has no such tool.
    """
    profile = native_profile(host)
    rollout = profile.rollout
    if rollout is None:
        return None
    for record in _opening(thread_id, OPENING_RECORDS, home, profile):
        ended, tool = rollout.spawn_declaration(record)
        if tool is not None:
            given = tool.get("parameters")
            named = given.get("properties") if isinstance(given, dict) else None
            held = named if isinstance(named, dict) else {}
            # The tool lists its roles in its own words or in those of an argument.
            said = (tool, *(each for each in held.values() if isinstance(each, dict)))
            words = "\n".join(str(each.get("description") or "") for each in said)
            return SpawnTool(words, frozenset(held), profile.host_id, rollout.spawn_tool)
        if ended:
            return None
    return None


def codex_reads_only(
    thread_id: str, *, home: str | Path | None = None, host: str = LEGACY_BINDING_APP
) -> bool:
    """Whether a Codex session opened in a sandbox that may only read, by its own rollout.

    Codex records each turn's sandbox ahead of the person's words. The first is read, within
    `TURN_RECORDS` records, and only this answer leaves it. An agent has its parent's sandbox.

    Args:
        thread_id: The session, by the id its rollout's name ends with.
        home: The same owned home used for session discovery and admission.

    Returns:
        Whether it may only read; False where the session has no rollout or records no sandbox.
    """
    profile = native_profile(host)
    rollout = profile.rollout
    if rollout is None:
        return False
    told = (
        rollout.reads_only(record) for record in _opening(thread_id, TURN_RECORDS, home, profile)
    )
    return next((answer for answer in told if answer is not None), False)
