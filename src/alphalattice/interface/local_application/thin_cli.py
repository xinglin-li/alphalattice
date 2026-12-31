"""The console's standard-library client for finite, caller-independent Host commands.

One Host serves per data root: it holds the root's lock (machine/host.lock) and writes
its endpoint record beside it (machine/host-endpoints/<workspace key>.json), so every checkout's
CLI on that root finds it. A command none answers starts the Host detached here (`start_host`,
the CLI's own `serve --detach`, which returns once the Host serves) and then sends, so a cold
command loads no product module either. A command that leaves its workspace to an agent
session's binding goes to the one Host answering on the root, which reads the binding; with none
answering, the full CLI's Host-backed operation takes the start. A detached Host stops after idle
unless residency is enabled. A resident Host releases idle resources and reopens them on the next
command. If its build differs, the next command replaces it.
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import select as readiness
import socket
import stat
import subprocess
import sys
import tempfile
from collections.abc import Buffer, Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime
from enum import IntEnum
from functools import lru_cache, partial
from pathlib import Path, PurePosixPath
from time import monotonic
from typing import Any, Final, Literal, NamedTuple
from urllib.parse import urlsplit

from alphalattice.capabilities.domain_contracts.host_stop import HOST_STOP_SECONDS
from alphalattice.capabilities.domain_contracts.project_layout import (
    DATA_ROOT_OPTION,
    INSTALLATION_SETTING,
    LAUNCH_SETTING,
    DataRootInvalid,
    installation,
    not_returning,
    own_launch,
    recorded_data_root,
    resolve_workspace_data_root,
)
from alphalattice.capabilities.domain_contracts.waits import (
    PROMPT_WAIT_SECONDS,
    WaitTimeout,
    wait_until,
)
from alphalattice.kernel.clock import wall_time_ns
from alphalattice.kernel.config import (
    AGENT_HOSTS,
    DATA_ROOT_ENV,
    HOST_RESIDENT_ENV,
    UNNAMED,
    Change,
    data_root,
    declare,
    project_declared,
    windows_shell_app,
)
from alphalattice.kernel.config import current as process_config
from alphalattice.kernel.door import (
    CLI_OPERATION as CLI_OPERATION,
)
from alphalattice.kernel.door import (
    OPERATIONS_PATH as OPERATIONS_PATH,
)
from alphalattice.kernel.door import (
    request_bytes,
)
from alphalattice.kernel.files import path_spelling, resolved_path
from alphalattice.kernel.identity import (
    RACY_SECONDS,
    FileDigestTrust,
    blake3_filename,
    canonical_json,
    identity_blake3,
    legacy_host_endpoint_sha256,
    tagged_blake3,
)
from alphalattice.kernel.storage import host_lease_held

ENDPOINT_FOLDER: Final = "host-endpoints"
"""The data root's endpoint records, one per served workspace, beside its lock."""
MANIFEST_NAME: Final = "research-workspace.json"
"""A workspace's manifest: only an initialized workspace starts a Host from a read."""
HOST_READY_SECONDS: Final = 300
"""How long a detached start has to report that it serves."""
START_SECONDS: Final = HOST_READY_SECONDS + 30.0
"""The detached start's ready wait and the time for its launcher to exit."""
CLIENT_HEADER: Final = "X-Alphalattice-Client"
WORKSPACE_HEADER: Final = "X-Alphalattice-Workspace"
INSTANCE_HEADER: Final = "X-Alphalattice-Instance"
AGENT_SESSION_VARIABLES: Final = tuple(
    (host.host_id, host.session_variable) for host in AGENT_HOSTS.values()
)
"""The native environment variable naming each vendor's session."""
CALL_TERMINAL: Final = "ALPHALATTICE_CALL_TERMINAL"
CLI_ENVIRONMENT: Final = (
    CALL_TERMINAL,
    "ALPHALATTICE_SHELL",
    "MSYSTEM",
    "TRACEPARENT",
    "BAGGAGE",
    *(variable for _vendor, variable in AGENT_SESSION_VARIABLES),
    "PATH",
    "VIRTUAL_ENV",
    "UV_RUN_RECURSION_DEPTH",
    "UV_TOOL_BIN_DIR",
    "XDG_BIN_HOME",
    "XDG_DATA_HOME",
    "HOME",
    "USERPROFILE",
    *(host.home_variable for host in AGENT_HOSTS.values() if host.home_variable),
    "PROGRAMDATA",
    "TMPDIR",
    "ALPHALATTICE_LAUNCH",
    "ALPHALATTICE_INSTALLATION",
)
"""The caller's settings a forwarded command reads, so the Host answers as the full CLI would in
the caller's shell: its agent session, the shell's command path, the folders where uv puts a
tool's command and each vendor's configuration folders, sent unchanged; as TMPDIR, the
temporary folder the caller's `tempfile` chose, where the Host counts the session's launch; and
as ALPHALATTICE_LAUNCH, a uvx caller's own launch (`project_layout.own_launch`), which the
commands the Host offers back start with; and as ALPHALATTICE_INSTALLATION, the caller's
installation kind, which the Host's words for that caller name."""
MAXIMUM_REQUEST_BODY_BYTES: Final = 128 * 1024
DEFAULT_HTTP_WAIT_SECONDS: Final = 120.0
DELIVERY_LOST: Final = "local_client.connection_lost_task_may_still_run"
CONTACT_TIMEOUT: Final = "local_client.host_contact_timeout"
TREE_MEMORY_LIMIT: Final = "spawn.tree_memory_limit"
HOST_ABORTED: Final = "spawn.host_aborted"
HOST_RESIDENT_INVALID: Final = "local_web.host_resident_invalid"
DETACHED_BREAKAWAY_DENIED: Final = "local_web.detached_breakaway_denied"
HOST_IN_AGENT_SANDBOX: Final = "local_web.host_start_in_agent_sandbox"
"""A Windows Codex session's own Host start, refused before launch: the MCP server starts it."""
HOST_START_REPLY_VARIABLE: Final = "ALPHALATTICE_HOST_START_REPLY"
HOST_START_REPLY_PREFIX: Final = b"alphalattice-host-start: "
FIRST_USE_NOTICE: Final = "first_use"
"""The one field of the line a serve prints first where the project's first use is unfinished."""
HOST_HELD_VARIABLE: Final = "ALPHALATTICE_HOST_HELD"
"""Set by a start that holds its Host: the alphalattice MCP server's. A Windows Host it starts
stays in that server's Job (`spawn.detached`). It chooses only how the Host is spawned: whether a
start may run at all is the launcher's reading of its own process token."""
HOST_LEFT_VARIABLE: Final = "ALPHALATTICE_HOST_LEFT"
"""Set by the start of a read (`leaves_hosts`): the launch leaves the Host it finds, and starts the
very workspace it names, never a project's first use."""
HOST_HELD: Final = "1"
HOST_HELD_IF_DENIED: Final = "if-denied"
"""Its two values: the Host is held; or it leaves its caller's Job, and is held only where the
system lets nothing leave it."""


class HostStartOutcome(IntEnum):
    """Exit codes for a launcher replying to the thin CLI."""

    READY = 0
    REFUSED = 2
    REUSED = 3
    HELD = 4
    """It serves, held by its caller's Job, which let it not leave (`HOST_HELD_IF_DENIED`)."""


# Extra positional arguments and options are opt-in at the same boundary as the command.
# No input/output files, follows, launchers or Session binding work cross this operation.
_COMMANDS: Final = {
    ("--help",): (0, frozenset()),
    ("-h",): (0, frozenset()),
    ("activity", "list"): (0, frozenset({"--after", "--limit"})),
    ("cpu-budget", "set"): (0, frozenset({"--cores", "--running", "--queue"})),
    ("goal", "show"): (1, frozenset()),
    ("input", "list"): (0, frozenset()),
    ("network", "show"): (0, frozenset()),
    ("operation", "list"): (0, frozenset({"--schema-operation"})),
    ("study", "list"): (0, frozenset()),
    ("study", "show"): (1, frozenset()),
    ("task", "list"): (0, frozenset()),
    ("task", "show"): (1, frozenset()),
    ("workspace", "show"): (0, frozenset()),
}
WORKSPACE_OPTION: Final = "--workspace"
_GLOBAL_VALUES: Final = frozenset(
    {WORKSPACE_OPTION, "--lang", "--view", "--goal", "--request-timeout"}
)
_VIEW_VALUES: Final = frozenset({"--section", "--next-from"})
_VIEW_SWITCHES: Final = frozenset({"--list-next"})
FORWARDED_COMMANDS: Final = frozenset(_COMMANDS)
"""The command words this client sends to a serving Host as a command line, never a stop or
cancel: those reach the Host under their own operation."""


class Invocation(NamedTuple):
    """A CLI form whose streams and effects fit an ordinary Host response."""

    workspace: Path | None
    """The named workspace (the caller's folder for help); None when the agent session's binding
    names it, which the Host reads."""
    timeout: float
    """How long the exchange may take: the request's own wait, and a waiting form's --max-wait."""
    starts: bool
    """Whether no answer starts the Host: a named workspace's command, never `--help`."""
    chinese: bool
    """Whether the line asks for a Chinese answer."""


class DeliveryLost(ValueError):
    """The Host may have executed the command, so it cannot be run again."""

    def __init__(self, code: str, workspace: Path, timeout: float) -> None:
        """Keep the workspace and exchange allowance needed for the recovery answer."""
        super().__init__(code)
        self.workspace, self.timeout = workspace, timeout


def _installed_build(package: Path) -> tuple[str, dict[str, str]]:
    """Read the wheel metadata beside the package this interpreter loaded."""
    from csv import Error, reader  # lazy: only a wheel reads RECORD

    prefix, suffix = "alphalattice-", ".dist-info"
    with os.scandir(package.parent) as entries:
        rows = [
            entry.name
            for entry in entries
            if entry.name.startswith(prefix) and entry.name.endswith(suffix) and entry.is_dir()
        ]
    if len(rows) != 1:
        raise ValueError("local_client.connection_unreadable")
    version = rows[0][len(prefix) : -len(suffix)]
    routing = f"{rows[0]}/entry_points.txt"
    try:
        with (package.parent / rows[0] / "RECORD").open(encoding="utf-8", newline="") as stream:
            files = {
                path: digest
                for path, digest, _size in reader(stream, strict=True)
                if digest and (path.startswith("alphalattice/") or path == routing)
            }
    except Error as error:
        raise ValueError("local_client.connection_unreadable") from error
    if routing not in files or len(files) < 2:
        raise ValueError("local_client.connection_unreadable")
    return version, files


def _editable_inputs(package: Path, root: Path) -> tuple[str, dict[str, Path], dict[str, object]]:
    """The checkout's input files by name and the declared routes this editable process resolves."""
    import tomllib  # lazy: editable package and routing declarations
    from importlib.metadata import PackageNotFoundError, distribution  # lazy: editable metadata

    from alphalattice.capabilities.domain_contracts import runtime_resources  # lazy: editable files

    def unreadable(error: OSError) -> None:
        raise error

    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    patterns = project["tool"]["setuptools"]["package-data"]["alphalattice"]
    paths: dict[str, Path] = {}
    for folder, children, names in package.walk(on_error=unreadable):
        children[:] = [name for name in children if name != "__pycache__"]
        relative = PurePosixPath(folder.relative_to(package).as_posix())
        prefix = folder.relative_to(root).as_posix()
        for name in names:
            if name.endswith(".py") or any((relative / name).full_match(p) for p in patterns):
                paths[f"{prefix}/{name}"] = folder / name

    manifest = runtime_resources.json_file(root / runtime_resources.RUNTIME_MANIFEST)
    for name in (
        *runtime_resources.external_resource_files(root, allow_missing_roots=True),
        *manifest["development_source_hashes"],
    ):
        paths[name] = runtime_resources.resource_path(root, name)

    declarations = project["project"]
    try:
        installed = distribution("alphalattice")
    except PackageNotFoundError:
        # Served from its source with nothing installed (a replay's shared environment): the
        # routes are the ones the source declares below, and its version the one it states.
        version, routing = str(declarations.get("version") or ""), None
    else:
        version, routing = installed.version, installed.read_text("entry_points.txt")
        if not routing:
            raise ValueError("local_client.connection_unreadable")
    declared = {
        "project.scripts": declarations.get("scripts", {}),
        "project.entry-points": declarations.get("entry-points", {}),
        "installed.entry_points.txt": routing,
    }
    return version, paths, declared


def _stamps(paths: Mapping[str, Path]) -> dict[str, list[int] | None]:
    """Each input's identity, size and change clocks; None for a resource it lacks."""
    stamps: dict[str, list[int] | None] = {}
    for name, path in paths.items():
        try:
            stamps[name] = list(FileDigestTrust.stamp(path))
        except FileNotFoundError:
            stamps[name] = None
    return stamps


def _stamp_code(version: str, stamps: Mapping[str, object], declared: Mapping[str, object]) -> str:
    inputs = {"version": version, "stamps": stamps, "declared": declared}
    return tagged_blake3(identity_blake3(canonical_json(inputs).encode("utf-8")))


def _editable_build(package: Path, root: Path) -> tuple[str, dict[str, object], str | None]:
    """Read the checkout inputs and the installed routes this editable process resolves, and the
    stamp code naming them while every input's stamp held across the hash and is settled
    (FileDigestTrust's rule), else None."""
    version, paths, declared = _editable_inputs(package, root)
    before = _stamps(paths)
    files: dict[str, object] = {}
    for name, path in paths.items():
        try:
            files[name] = FileDigestTrust.fresh_digest(path)
        except FileNotFoundError:
            # A frozen checkout can omit resources used only by another command.
            files[name] = None
    files.update(declared)
    settled = wall_time_ns() - int(RACY_SECONDS * 10**9)
    held = (
        _stamps_trusted()
        and before == _stamps(paths)
        and all(stamp is None or max(stamp[-2:]) < settled for stamp in before.values())
    )
    return version, files, _stamp_code(version, before, declared) if held else None


def _stamps_trusted() -> bool:
    """Whether a stamp may stand for the bytes it names: FileDigestTrust's switch, off only with
    ``ALPHALATTICE_FILE_TRUST=0``, when every read hashes (the content-proof path)."""
    from alphalattice.capabilities.domain_contracts.environment import (  # lazy: stamp path
        file_trust,
    )

    return file_trust()


@lru_cache(maxsize=1)
def _build() -> tuple[str, str, str | None]:
    package = Path(__file__).resolve().parents[2]
    root = package.parent.parent
    inputs: Mapping[str, object]
    stamp: str | None = None
    if package.parent.name == "src" and (root / "pyproject.toml").is_file():
        version, inputs, stamp = _editable_build(package, root)
    else:
        version, inputs = _installed_build(package)
    if not version:
        raise ValueError("local_client.connection_unreadable")
    code = identity_blake3(canonical_json(inputs).encode("utf-8"))
    return version, tagged_blake3(code), stamp


def host_build() -> tuple[str, str]:
    """Identify this process's version, code, runtime resources and routes (read once per
    process: `_build`)."""
    version, code, _ = _build()
    return version, code


def host_build_stamp() -> str | None:
    """The stamp code of an editable build's inputs, which the Host publishes beside its build
    code so a command proves the same build by stamps alone; None for a wheel, whose RECORD is
    already cheap to read, when an input changed while it was hashed, or with trust off."""
    return _build()[2]


def _read_stamp() -> str | None:
    """This checkout's editable inputs' stamp code as they are now, read without hashing a file."""
    package = Path(__file__).resolve().parents[2]
    root = package.parent.parent
    if package.parent.name != "src" or not (root / "pyproject.toml").is_file():
        return None
    version, paths, declared = _editable_inputs(package, root)
    return _stamp_code(version, _stamps(paths), declared)


@dataclass
class _ProcessBuildProof:
    """The editable stamp and the content identity bound to this command process."""

    stamp: str | None
    content: tuple[str, str] | None = None


@lru_cache(maxsize=1)
def _process_stamp() -> _ProcessBuildProof:
    """Keep the in-process proof, using the content already read when available."""
    if _build.cache_info().currsize:
        version, code, stamp = _build()
        return _ProcessBuildProof(stamp, (version, code))
    return _ProcessBuildProof(_read_stamp())


def _workspace_location(workspace: Path) -> bytes:
    return os.fsencode(os.path.normcase(workspace))


def issued_workspace_key(workspace: Path) -> str:
    """Bind a request to the workspace spelling in its issued connection record."""
    return tagged_blake3(identity_blake3(_workspace_location(workspace)))


def workspace_connection_key(workspace: Path) -> str:
    """Bind new records and workspace identities to the canonical location."""
    return issued_workspace_key(resolved_path(workspace))


def connection_path(workspace: Path) -> Path:
    """Locate the endpoint record of `workspace`'s Host on this process's data root without
    following a link out of its folder."""
    return endpoint_path(data_root(), workspace)


def ended_path(workspace: Path) -> Path:
    """Where the Host serving `workspace` says its memory budget ended it, beside its endpoint
    record: that Host can answer nothing once ended, so the client whose connection it lost reads
    the cause here, and the next Host marks the Task it ran with it (`host_ended`)."""
    return connection_path(workspace).with_suffix(".ended")


def host_abort_path(workspace: Path) -> Path:
    """Where the serving Host's fatal handler records an abort, beside its endpoint."""
    abort = connection_path(workspace).with_suffix(".abort")
    _existing_end_receipt(abort)
    return abort


def _existing_end_receipt(path: Path) -> bool:
    """Check the literal sibling in the endpoint's already confined directory."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if (
        not stat.S_ISREG(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or info.st_nlink != 1
    ):
        raise ValueError("local_client.connection_path_escapes_workspace")
    return True


ABORT_INSTANCE_PREFIX: Final = b"Host instance: "
END_RECEIPT_BYTES: Final = 64 * 1024 + 1
"""The most of a memory end record read: its budget, peak and at most sixteen bounded member
rows fit far within it; a longer file is unreadable, as before."""


def _memory_end(path: Path) -> dict[str, Any] | None:
    """The memory end receipt its Host wrote at `path`, or None when there is none or it is
    unreadable."""
    try:
        if _existing_end_receipt(path):
            with path.open("rb") as memory_file:
                record = json.loads(memory_file.read(END_RECEIPT_BYTES))
                return record if isinstance(record, dict) else None
    except (OSError, ValueError):
        pass
    return None


def host_ended(
    workspace: Path, *, instance: str | None = None
) -> Literal["spawn.host_aborted", "spawn.tree_memory_limit"] | None:
    """Read the recorded end. An in-flight client must match its addressed Host instance."""
    return host_end(workspace, instance=instance)[0]


def host_end(
    workspace: Path, *, instance: str | None = None
) -> tuple[Literal["spawn.host_aborted", "spawn.tree_memory_limit"] | None, dict[str, object]]:
    """The recorded end and, from that same read when a memory budget ended the tree, its kind,
    budget, peak and holders: each member's commit and resident bytes, or why none were read.
    An in-flight client must match its addressed Host instance."""
    ended, tree, _path = host_end_receipt(workspace, instance=instance)
    return ended, tree


def host_end_receipt(
    workspace: Path, *, instance: str | None = None
) -> tuple[
    Literal["spawn.host_aborted", "spawn.tree_memory_limit"] | None, dict[str, object], Path | None
]:
    """Read the canonical or older receipt with its actual confined path."""
    path = ended_path(workspace)
    ended, tree, used = _read_end_receipt(path, instance)
    if ended is not None:
        return ended, tree, used
    if (old := _prefixed_endpoint_path(data_root(), workspace)) is not None:
        return _read_end_receipt(old.with_suffix(".ended"), instance)
    return None, {}, None


def _read_end_receipt(
    path: Path, instance: str | None
) -> tuple[
    Literal["spawn.host_aborted", "spawn.tree_memory_limit"] | None, dict[str, object], Path | None
]:
    record = _memory_end(path)
    if (
        isinstance(record, dict)
        and record.get("failure_code") == TREE_MEMORY_LIMIT
        and (instance is None or record.get("instance") == instance)
    ):
        ended = {
            f"ended_{name}": record[name]
            for name in ("kind", "budget_bytes", "peak_bytes", "members", "members_absent")
            if name in record
        }
        if "members" not in record and "members_absent" not in record:
            ended["ended_members_absent"] = "not recorded by its Host"
        return TREE_MEMORY_LIMIT, ended, path
    try:
        abort = path.with_suffix(".abort")
        if _existing_end_receipt(abort):
            with abort.open("rb") as trace:
                line = trace.readline(160).rstrip(b"\r\n")
                if line.startswith(ABORT_INSTANCE_PREFIX):
                    if instance is not None and line != ABORT_INSTANCE_PREFIX + instance.encode():
                        return None, {}, None
                    line = trace.readline(48).rstrip(b"\r\n")
                elif instance is not None:
                    return None, {}, None
                if line == b"Fatal Python error: Aborted":
                    return HOST_ABORTED, {}, abort
    except OSError:
        pass
    return None, {}, None


def delivery_loss(
    workspace: Path, *, instance: str
) -> Literal[
    "local_client.connection_lost_task_may_still_run",
    "spawn.host_aborted",
    "spawn.tree_memory_limit",
]:
    """Only a readable end receipt turns a broken exchange into a confirmed Host loss."""
    try:
        return host_ended(workspace, instance=instance) or DELIVERY_LOST
    except (OSError, ValueError):
        return DELIVERY_LOST


def endpoint_path(root: Path, workspace: Path) -> Path:
    """The endpoint record a Host serving `workspace` on data root `root` writes, beside the
    root's lock under the workspace's key; the record names the workspace it serves."""
    return _endpoint_path(root, blake3_filename(workspace_connection_key(workspace)))


def legacy_endpoint_path(root: Path, workspace: Path) -> Path:
    """The record a 0.2.9 Host writes and the request key it accepts as the filename stem."""
    return _endpoint_path(
        root, legacy_host_endpoint_sha256(_workspace_location(workspace.resolve()))
    )


def _prefixed_endpoint_path(root: Path, workspace: Path) -> Path | None:
    """Find a still-serving endpoint issued under a Windows extended drive or UNC spelling."""
    if os.name != "nt":
        return None
    ordinary = resolved_path(workspace)
    name = os.fspath(ordinary)
    prefix = os.sep * 2 + "?" + os.sep
    if ordinary.drive.endswith(":"):
        spelled = prefix + name
    elif ordinary.drive.startswith(os.sep * 2) and not name.startswith(
        (prefix, os.sep * 2 + "." + os.sep)
    ):
        spelled = prefix + "UNC" + os.sep + name[2:]
    else:
        return None
    return _endpoint_path(root, blake3_filename(issued_workspace_key(Path(spelled))))


def host_endpoint_paths(root: Path, workspace: Path) -> tuple[Path, Path, Path]:
    """Find the endpoint paths used by this build, 0.2.9 and 0.2.7."""
    return (
        endpoint_path(root, workspace),
        legacy_endpoint_path(root, workspace),
        workspace / "runtime/local-research-connection.json",
    )


def _endpoint_path(root: Path, key: str) -> Path:
    folder = root.resolve() / "machine" / ENDPOINT_FOLDER
    path = folder / f"{key}.json"
    if path.is_symlink() or not resolved_path(path).is_relative_to(path_spelling(folder)):
        raise ValueError("local_client.connection_path_escapes_workspace")
    return path


def connection_port(
    schema_id: str, workspace: str, workspace_id: str, url: str, instance: str, token: str
) -> int:
    """Validate the connection record and admit only its plain IPv4 loopback port."""
    values = (schema_id, workspace, workspace_id, url, instance, token)
    if (
        not all(isinstance(value, str) for value in values)
        or schema_id != "local-research-connection"
        or not workspace_id
        or not 16 <= len(instance) <= 128
        or not 32 <= len(token) <= 128
    ):
        raise ValueError("local_client.connection_unreadable")
    try:
        target = urlsplit(url)
        port = target.port
    except ValueError:
        raise ValueError("local_client.connection_not_local") from None
    if (
        not Path(workspace).is_absolute()
        or target.scheme != "http"
        or target.hostname != "127.0.0.1"
        or not port
        or target.username is not None
        or target.password is not None
        or target.path not in ("", "/")
        or target.query
        or target.fragment
        or url.rstrip("/") != f"http://127.0.0.1:{port}"
    ):
        raise ValueError("local_client.connection_not_local")
    return port


def select(argv: list[str], cwd: Path) -> Invocation | None:
    """Select a declared form and its workspace before either side runs a command."""
    words: list[str] = []
    options: dict[str, str] = {}
    remaining = iter(argv)
    for argument in remaining:
        name, equal, value = argument.partition("=")
        if name in _VIEW_SWITCHES:
            if equal:
                return None
            options[name] = ""
        elif name.startswith("--") and name != "--help":
            value = value if equal else next(remaining, "")
            if not value or value.startswith(("-", "@")):
                return None
            options[name] = value
        else:
            if argument.startswith("@") or (
                name.startswith("-") and argument not in {"-h", "--help"}
            ):
                return None
            words.append(argument)
    command = tuple(words[:2])
    rule = _COMMANDS.get(command)
    if rule is None or len(words) - len(command) > rule[0]:
        return None
    help_only = command in {("-h",), ("--help",)}
    admitted = _GLOBAL_VALUES if help_only else _GLOBAL_VALUES | _VIEW_VALUES | _VIEW_SWITCHES
    if options.keys() - admitted - rule[1]:
        return None
    named = options.get(WORKSPACE_OPTION)
    bound = named is None and not help_only
    try:
        timeout = float(options.get("--request-timeout", DEFAULT_HTTP_WAIT_SECONDS))
        workspace = None if bound else (cwd / named if named is not None else cwd).resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    if not 0 < timeout <= 600:
        return None
    return Invocation(
        workspace,
        timeout,
        starts=workspace is not None and not help_only,
        chinese=options.get("--lang") == "zh",
    )


def agent_session_values(environ: Mapping[str, str]) -> dict[str, str]:
    """Read each vendor's raw session value before its caller interprets it."""
    return {vendor: environ.get(name, "") for vendor, name in AGENT_SESSION_VARIABLES}


def name_the_folders_session() -> None:
    """Name the session of an agent whose app names none: the folder it set AlphaLattice up in.

    Such an app is known by one thing, the mark its setup left there, so everything asked from
    that folder is one session's. A command inside a named app's session keeps that app's, and a
    mark that setup's own reader refuses names nobody.
    """
    if _agent():
        return
    unnamed, here = AGENT_HOSTS[UNNAMED], Path.cwd()
    try:
        folder = next(
            (
                one
                for one in (here, *here.parents)
                if project_declared(one, unnamed.configuration, UNNAMED)
            ),
            None,
        )
    except (OSError, ValueError):
        return
    if folder is not None:
        session = f"folder-{workspace_connection_key(folder).rpartition(':')[2][:16]}"
        declare(Change("agent-folder", {unnamed.session_variable: session}))


def opens_example(argv: Sequence[str]) -> bool:
    """Whether a line is the example's: its first word past the global options is `demo`. It has no
    folder, no data and no session of anybody's, so it is chosen before any of them is read."""
    words = iter(argv)
    for word in words:
        if not word.startswith("-"):
            return word == "demo"
        if word in _GLOBAL_VALUES or word == DATA_ROOT_OPTION:
            next(words, None)  # its value; `--name=value` holds its own
    return False


def caller_settings() -> dict[str, str]:
    """The settings a command carries to where it runs, its own launch among them."""
    values = process_config().public
    named = {key: values[key] for key in CLI_ENVIRONMENT if key in values}
    named[CALL_TERMINAL] = "1" if sys.stdin.isatty() else "0"
    named["TMPDIR"] = os.path.abspath(tempfile.gettempdir())  # "." too, in the caller
    named[INSTALLATION_SETTING] = installation()
    launch = own_launch()
    return {**named, **({LAUNCH_SETTING: json.dumps(list(launch))} if launch else {})}


@lru_cache(maxsize=1)
def pipe_answer_encoding() -> Literal["ascii", "utf-8"]:
    """Use UTF-8 for POSIX pipes and Windows readers using Git Bash or console page 65001."""
    if sys.platform != "win32" or process_config().public.get("MSYSTEM"):
        return "utf-8"
    import ctypes  # lazy: the console code page is Windows-only

    try:
        return "utf-8" if ctypes.windll.kernel32.GetConsoleOutputCP() == 65001 else "ascii"
    except (AttributeError, OSError):
        return "ascii"


def _styles(*, chinese: bool) -> list[list[str | None]]:
    streams = (sys.stdout, sys.stderr)  # noqa: TID251  # match the console encoding
    stdout, stderr = streams
    output: list[str | None] = (
        ["ascii" if stdout.isatty() else pipe_answer_encoding(), "backslashreplace"]
        if chinese
        else [stdout.encoding, stdout.errors]
    )
    return [output, [stderr.encoding, stderr.errors]]


def read_host_endpoint(path: Path, *, workspace: Path | None = None) -> dict[str, str] | None:
    """An endpoint record, validated; None when no Host has written it."""
    try:
        with path.open("rb") as stream:
            raw = stream.read(4097)
    except FileNotFoundError:
        return None
    except OSError:
        raise ValueError("local_client.connection_unreadable") from None
    if len(raw) > 4096:
        raise ValueError("local_client.connection_unreadable")
    try:
        record = json.loads(raw)
    except (ValueError, RecursionError):
        raise ValueError("local_client.connection_unreadable") from None
    if not isinstance(record, dict):
        raise ValueError("local_client.connection_unreadable")
    try:
        connection_port(
            record.get("schema_id", "local-research-connection"),
            record["workspace"],
            record["workspace_id"],
            record["url"],
            record["instance"],
            record["token"],
        )
    except KeyError:
        raise ValueError("local_client.connection_unreadable") from None
    if workspace is not None and resolved_path(Path(record["workspace"])) != resolved_path(
        workspace
    ):
        raise ValueError("local_client.connection_unreadable")
    return dict(record)


class _DeadlineSocket(socket.socket):
    """Every socket operation spends the same loopback exchange deadline."""

    def __init__(self, deadline: float) -> None:
        super().__init__(socket.AF_INET, socket.SOCK_STREAM)
        self.deadline = deadline

    def _remaining(self) -> None:
        seconds = self.deadline - monotonic()
        if seconds <= 0:
            raise TimeoutError("Host exchange deadline")
        self.settimeout(seconds)

    def connect(self, address: tuple[object, ...] | str | Buffer | int) -> None:
        self._remaining()
        super().connect(address)

    def sendall(self, data: Buffer, flags: int = 0) -> None:
        self._remaining()
        super().sendall(data, flags)

    def recv_into(self, buffer: Buffer, nbytes: int = 0, flags: int = 0) -> int:
        if (cancel := _CONTACT_CANCEL.get()) is None:
            self._remaining()
        else:
            seconds = max(0.0, self.deadline - monotonic())
            readable, _, _ = readiness.select([self, cancel], [], [], seconds)
            if cancel in readable:
                raise RuntimeError("The caller ended its Host contact")
            if not readable:
                raise TimeoutError("Host exchange deadline")
            self.setblocking(False)
        return super().recv_into(buffer, nbytes, flags)


_CONTACT_CANCEL: ContextVar[socket.socket | None] = ContextVar("host_contact_cancel", default=None)


@contextmanager
def host_contact_lifetime() -> Iterator[Callable[[], None]]:
    """Give a Host reader an EOF signal that also wakes a timed Windows read."""
    reader, writer = (
        socket.socketpair(socket.AF_INET) if sys.platform == "win32" else socket.socketpair()
    )
    with reader, writer:
        scope = _CONTACT_CANCEL.set(reader)
        try:
            yield partial(writer.shutdown, socket.SHUT_WR)
        finally:
            _CONTACT_CANCEL.reset(scope)


def _connect_by(
    deadline: float, address: tuple[str, int], _timeout: float, source: None
) -> socket.socket:
    assert source is None
    transport = _DeadlineSocket(deadline)
    try:
        transport.connect(address)
    except BaseException:
        transport.close()
        raise
    return transport


def loopback_connection(
    port: int | None, timeout: float, deadline: float
) -> http.client.HTTPConnection:
    """Use one deadline for connect, request, response headers and every body read."""
    exchange = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    if hasattr(exchange, "_create_connection"):
        exchange._create_connection = partial(_connect_by, deadline)
    return exchange


def _connect(record: Mapping[str, str], timeout: float) -> http.client.HTTPConnection | None:
    """Connect to the record's Host, preserving a Windows Codex permission refusal."""
    port = urlsplit(record["url"]).port
    exchange = loopback_connection(port, timeout, monotonic() + timeout)
    exchange.auto_open = 0  # a closed connection never reopens, to whatever holds the port then
    try:
        exchange.connect()
    except OSError as error:
        exchange.close()
        if isinstance(error, TimeoutError):
            raise
        if sys.platform == "win32" and getattr(error, "winerror", None) == 10013:
            sessions = agent_session_values(process_config().public)
            if failure := windows_shell_app(sessions).behavior.windows_loopback_failure:
                raise ValueError(failure) from error
        return None
    return exchange


_ATTEMPTS: ContextVar[set[tuple[Path, Path]] | None] = ContextVar("host_starts", default=None)
"""The (data root, workspace) pairs the running console command has started a Host for."""


@dataclass(slots=True)
class Opening:
    """A folder that a question may make a research workspace."""

    workspace: Path
    made: bool = False
    """Whether this command's own start made it one."""


HOST_STARTER: ContextVar[Callable[[Path], HostStartOutcome] | None] = ContextVar(
    "host_starter", default=None
)
"""How this call starts a Host, where the process that answers it may hold one: the MCP server's."""
_LEAVES_HOSTS: ContextVar[bool] = ContextVar("leaves_hosts", default=False)
OPENING: ContextVar[Opening | None] = ContextVar("workspace_opening", default=None)
"""Set by `cli.main` for a question whose workspace is a new folder (`host_lookup.may_open`)."""


@contextmanager
def leaves_hosts(leaves: bool = True) -> Iterator[None]:
    """A scope whose starts and attachments leave a Host of another build as it is, where they
    would else have it hand over (`connect_current_host`): a read's that names no workspace."""
    scope = _LEAVES_HOSTS.set(leaves or _LEAVES_HOSTS.get())
    try:
        yield
    finally:
        _LEAVES_HOSTS.reset(scope)


def leaving_hosts() -> bool:
    """Whether this start or attachment is in such a scope."""
    return _LEAVES_HOSTS.get()


@contextmanager
def one_command() -> Iterator[None]:
    """One command's scope, which every caller of one holds, a console and an app's tool server
    alike. It makes one Host start attempt per workspace, whichever of its paths (this one, or the
    full CLI's) reaches the start first; and once it is answered its process keeps no file of the
    data root open. A server lives as long as its app: on Windows a file it kept would hold the
    folder in its place, and elsewhere it would go on reading one that was set aside."""
    scope = _ATTEMPTS.set(set())
    try:
        yield
    finally:
        _ATTEMPTS.reset(scope)
        # Only a command that read the data layer in this process has loaded its owner.
        owner = sys.modules.get("alphalattice.foundation.data_layer.history_runtime")
        if owner is not None:
            owner.release_catalog_surfaces()


def configured_residency() -> bool | None:
    """Read the setting for a new Host. None names an invalid configured value."""
    value = process_config().get(HOST_RESIDENT_ENV, "0")
    return value == "1" if value in {"0", "1"} else None


class HostStartRefusal(RuntimeError):
    """The Host launcher supplied a typed refusal for the original CLI caller."""

    def __init__(
        self, answer: dict[str, object] | HostContact, *, workspace: Path | None = None
    ) -> None:
        """Preserve a launcher answer or a contact refusal with its selected workspace."""
        self.workspace = workspace
        if isinstance(answer, HostContact):
            self.contact: HostContact | None = answer
            self.answer: dict[str, object] = {}
            super().__init__(host_contact_failure(answer))
        else:
            self.contact = None
            self.answer = answer
            super().__init__(str(answer["failure_code"]))


def _read_host_start_refusal(diagnostics: bytes, workspace: Path, root: Path) -> None:
    line = next(
        (item for item in diagnostics.splitlines() if item.startswith(HOST_START_REPLY_PREFIX)),
        None,
    )
    if line is None:
        return
    try:
        answer = json.loads(line.removeprefix(HOST_START_REPLY_PREFIX))
    except ValueError:
        return
    if (
        isinstance(answer, dict)
        and answer.get("status") == HostStartOutcome.REFUSED.name
        and answer.get("failure_code") == HOST_IN_AGENT_SANDBOX
        and answer.get("workspace") == str(workspace)
        and answer.get("data_root") == str(root)
    ):
        raise HostStartRefusal(answer)


def start_host(workspace: Path) -> HostStartOutcome:
    """Ask the detached launcher to start or reuse the data root's Host for `workspace`.

    It runs the CLI's own `serve --detach` as a child, so this process loads no product module;
    that start returns when the Host serves (its ready signal) or refuses, the root's lock
    deciding whether this workspace may have it. Only an initialized workspace starts a Host
    from a command, or the new folder a question opens (`OPENING`), once in a console command's
    scope (`one_command`).
    """
    root = data_root().resolve()
    attempts, attempt = _ATTEMPTS.get(), (root, workspace)
    opening = OPENING.get()
    if opening is not None and opening.workspace != workspace:
        opening = None
    if not (workspace / MANIFEST_NAME).is_file() and opening is None:
        return HostStartOutcome.REFUSED
    if configured_residency() is None:
        return HostStartOutcome.REFUSED
    if attempts is not None:
        if attempt in attempts:
            return HostStartOutcome.REFUSED
        attempts.add(attempt)
    if (start := HOST_STARTER.get()) is not None:
        return start(workspace)
    command = [
        sys.executable,
        "-m",
        "alphalattice.control.product_host.composition.entry",
        "serve",
        "--workspace",
        str(workspace),
        "--detach",
        "--no-browser",
    ]
    config = process_config()
    sessions = agent_session_values(config.public)
    report_refusal = os.name == "nt" and bool(
        windows_shell_app(sessions).behavior.windows_server_start
    )
    environment = config.child_environment()
    environment[HOST_START_REPLY_VARIABLE] = "1"
    if leaving_hosts():
        environment[HOST_LEFT_VARIABLE] = "1"
    try:
        started = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,  # the launch line carries the session's key
            stderr=subprocess.PIPE if report_refusal else subprocess.DEVNULL,
            env=environment,
            timeout=START_SECONDS,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return HostStartOutcome.REFUSED
    if report_refusal and started.returncode == HostStartOutcome.REFUSED and started.stderr:
        _read_host_start_refusal(started.stderr, workspace, root)
    if started.returncode == HostStartOutcome.READY:
        if opening is not None:
            opening.made = True
        return HostStartOutcome.READY
    if started.returncode == HostStartOutcome.REUSED:
        return HostStartOutcome.REUSED
    return HostStartOutcome.REFUSED


def serve_held(
    workspace: Path,
    data_root_named: Path | None = None,
    *,
    port: int = 0,
    resident: bool = False,
    no_resident: bool = False,
    may_leave: bool = False,
) -> tuple[int, str]:
    """Start or reuse `workspace`'s Host as this process's own: the alphalattice MCP server's
    start, which runs outside its agent's sandbox, so the Host never takes a turn's token.

    It runs the CLI's own `serve --detach --no-browser` with `HOST_HELD_VARIABLE`, so on Windows
    the Host stays in this server's Job and ends with it; one that ``may_leave`` goes on after
    this server, as a terminal's does, and is held only where the system lets nothing leave
    (`HostStartOutcome.HELD`). It returns that launch's exit status
    and what it printed: the launch line with its key, a reuse, or a typed refusal; a launch
    past `START_SECONDS` is a refusal with nothing printed.
    ``data_root_named`` is the workspace's recorded root, or the one the data-root owner chose
    for an unbound workspace; ``port``, ``resident`` and ``no_resident`` are the launch's own
    settings.

    These interpreters run with the person's own token, so they import only from the
    installation: each runs isolated (`-I`: no working directory, user site or `PYTHON*`
    variable), its environment carries no `PYTHON*` variable, and the Host's own spawn names
    the installation's source root alone (`web_launcher._detach`). Nor does an inherited data
    root reach a held one: the root is the one named here, or the CLI's own default.
    """
    environment = process_config().child_environment()
    for name in [name for name in environment if name.upper().startswith("PYTHON")]:
        del environment[name]
    if not may_leave:
        environment.pop(DATA_ROOT_ENV, None)
    environment[HOST_HELD_VARIABLE] = HOST_HELD_IF_DENIED if may_leave else HOST_HELD
    if leaving_hosts():
        environment[HOST_LEFT_VARIABLE] = "1"
    if data_root_named is not None:
        environment[DATA_ROOT_ENV] = str(data_root_named)
    try:
        started = subprocess.run(
            [
                sys.executable,
                "-I",
                "-m",
                "alphalattice.control.product_host.composition.entry",
                "serve",
                "--workspace",
                str(workspace),
                "--port",
                str(port),
                "--detach",
                "--no-browser",
                *(["--resident"] if resident else []),
                *(["--no-resident"] if no_resident else []),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=environment,
            timeout=START_SECONDS,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        return HostStartOutcome.REFUSED, ""
    return started.returncode, started.stdout.decode("utf-8", "replace")


def _serving(selected: Invocation) -> tuple[dict[str, str], http.client.HTTPConnection] | None:
    """The record and a connection to the Host serving the selected workspace, starting the data
    root's Host when none answers and the command starts one; None when no Host serves it, and
    the full CLI answers."""
    if selected.workspace is None:
        contact = connect_current_host(None, selected.timeout)
        if contact.status == "OCCUPIED":
            raise HostStartRefusal(contact)
        return contact.serving
    contact = connect_current_host(
        selected.workspace, selected.timeout, mode="start" if selected.starts else "observe"
    )
    if contact.status in {"OCCUPIED", "REFUSED"}:
        raise HostStartRefusal(contact, workspace=selected.workspace)
    return contact.serving


def _root_contact(
    root: Path,
    workspace: Path | None,
    timeout: float,
    *,
    checked: Path | None = None,
    departing: str | None = None,
) -> HostContact:
    """Read the unique Host that proves its published endpoint on this root."""
    deadline = monotonic() + timeout
    folder = root / "machine" / ENDPOINT_FOLDER
    try:
        with os.scandir(folder) as entries:
            paths = [
                Path(e.path) for e in entries if e.name.endswith(".json") and not e.is_symlink()
            ]
    except FileNotFoundError:
        return HostContact("ABSENT")
    found = []
    try:
        for path in sorted(paths):
            if path == checked:
                continue
            record = read_host_endpoint(path)
            if record is None or (
                record["instance"] == departing
                and workspace is not None
                and resolved_path(record["workspace"]) == path_spelling(workspace)
            ):
                continue
            remaining = deadline - monotonic()
            if remaining <= 0:
                return HostContact("REFUSED", failure_code=CONTACT_TIMEOUT)
            if (exchange := _connect(record, remaining)) is not None:
                found.append((path, record, exchange))
        if len(found) == 1:
            path, record, exchange = found[0]
            owner = Path(record["workspace"])
            foreign = workspace is not None and resolved_path(owner) != path_spelling(workspace)
            current = _current_build(record)
            legacy_key = (
                path.stem if not current and path == legacy_endpoint_path(root, owner) else None
            )
            if _confirmed(record, exchange, workspace_key=legacy_key):
                if foreign or not current:
                    return HostContact(
                        "OCCUPIED",
                        record,
                        failure_code="data_layer.host_running",
                        other_build=not current and not foreign,
                    )
                found.clear()
                return HostContact("SERVING", record, exchange)
            found.clear()
            return HostContact("REFUSED", failure_code="local_client.connection_unreadable")
        return (
            HostContact("REFUSED", failure_code="local_client.connection_unreadable")
            if found
            else HostContact("ABSENT")
        )
    except TimeoutError:
        return HostContact("REFUSED", failure_code=CONTACT_TIMEOUT)
    finally:
        for _, _, exchange in found:
            exchange.close()


def _confirmed(
    record: Mapping[str, str],
    exchange: http.client.HTTPConnection,
    *,
    workspace_key: str | None = None,
) -> bool:
    """Whether the listener at a record's port is the Host it names: a request carrying no caller
    data, which only that Host's token admits and which it declines as no command. The command
    then goes on this same connection; a failed proof closes it."""
    try:
        body = json.dumps({"operation": CLI_OPERATION}).encode("ascii")
        exchange.request(
            "POST",
            OPERATIONS_PATH,
            body=body,
            headers=_headers(record, workspace_key=workspace_key),
        )
        response = exchange.getresponse()
        if response.status == 200 and json.loads(response.read()) == {"cli": "local"}:
            return True
    except TimeoutError:
        exchange.close()
        raise
    except (OSError, ValueError, http.client.HTTPException):
        pass
    exchange.close()
    return False


def _headers(record: Mapping[str, str], *, workspace_key: str | None = None) -> dict[str, str]:
    return {
        "Content-Type": "application/json",
        CLIENT_HEADER: record["token"],
        WORKSPACE_HEADER: workspace_key or issued_workspace_key(Path(record["workspace"])),
        INSTANCE_HEADER: record["instance"],
    }


def matches_host_build(version: object, code: object, stamp: object = None) -> bool:
    """Match the process's version and content hash. A trusted stamp can supply that proof
    without hashing locally. Once proved, the content identity survives a Host restart."""
    offered = (version, code)
    trusted_stamp = isinstance(stamp, str) and _stamps_trusted()
    if not trusted_stamp and not _process_stamp.cache_info().currsize:
        return offered == host_build()
    proof = _process_stamp()
    if proof.content is None:
        if (
            trusted_stamp
            and stamp == proof.stamp
            and isinstance(version, str)
            and isinstance(code, str)
        ):
            proof.content = (version, code)
        else:
            proof.content = host_build()
    return offered == proof.content


def _retire(
    record: Mapping[str, str],
    exchange: http.client.HTTPConnection,
    timeout: float,
    *,
    workspace_key: str | None = None,
    requested: Callable[[], None] | None = None,
) -> float:
    """Ask only the authenticated old Host to stop and return its existing deadline."""
    deadline: float = monotonic() + min(timeout, HOST_STOP_SECONDS)
    transport = getattr(exchange, "sock", None)
    if isinstance(transport, _DeadlineSocket):
        deadline = transport.deadline = min(deadline, transport.deadline)
    try:
        headers = {**_headers(record, workspace_key=workspace_key), "Connection": "close"}
        if requested is not None:
            requested()
        exchange.request(
            "POST",
            OPERATIONS_PATH,
            body=b'{"operation":"HOST_STOP"}',
            headers=headers,
        )
        response = exchange.getresponse()
        answer = json.loads(response.read())
        if (
            response.status != 200
            or not isinstance(answer, dict)
            or answer.get("status") != "HOST_STOPPING"
        ):
            raise ValueError("local_client.connection_unreadable")
    finally:
        exchange.close()

    return deadline


def stop_host_of(root: Path, requested: Callable[[Path, str], None]) -> None:
    """Ask the Host that serves this data root to stop, whichever workspace of it that is, and wait
    until it has let the root go. Name the workspace at the request, before it acknowledges."""
    contact = _root_contact(root, None, HOST_STOP_SECONDS)
    if contact.status != "SERVING" or contact.record is None or contact.exchange is None:
        return
    record = contact.record
    workspace = Path(record["workspace"])
    try:
        deadline = _retire(
            record,
            contact.exchange,
            HOST_STOP_SECONDS,
            requested=partial(requested, workspace, record["instance"]),
        )
    except (OSError, ValueError, http.client.HTTPException) as error:
        raise ValueError("data_root_return.still_running") from error
    if _wait_for_handover(root, workspace, record["instance"], deadline).status != "ABSENT":
        raise ValueError("data_root_return.still_running")


def recover_host_after_stop(root: Path, workspace: Path, departing: str) -> HostStartOutcome:
    """Start the workspace's Host, or prove that a reused Host is a serving replacement."""
    started = start_host(workspace)
    if started is not HostStartOutcome.REUSED:
        return started
    contact = _root_contact(root, workspace, HOST_STOP_SECONDS)
    if contact.exchange is not None:
        contact.exchange.close()
    if contact.status == "SERVING" and contact.record and contact.record["instance"] != departing:
        return HostStartOutcome.REUSED
    return HostStartOutcome.REFUSED


def _wait_for_handover(
    root: Path, workspace: Path, departing: str | None, deadline: float
) -> HostContact:
    """Wait for this root's writer lease to be released or its serving holder to answer."""

    def settled(left: float) -> HostContact | None:
        if not host_lease_held(root):
            return HostContact("ABSENT")
        holder = _root_contact(root, workspace, left, departing=departing)
        if holder.status in {"SERVING", "OCCUPIED"}:
            return holder
        if holder.failure_code == CONTACT_TIMEOUT or (
            holder.status == "REFUSED" and monotonic() < deadline
        ):
            return holder
        return None

    remaining = deadline - monotonic()
    if remaining > 0:
        try:
            # A release is answered within a quarter second, jitter included, not up to 2 s late.
            contact: HostContact = wait_until(
                settled,
                timeout=remaining,
                what="the Host writer lease to release",
                max_interval=PROMPT_WAIT_SECONDS,
            )
            return contact
        except WaitTimeout:
            pass
    return HostContact("REFUSED", failure_code="local_client.host_handover_pending")


HostContactFailure = Literal[
    "data_layer.host_running",
    "local_client.codex_loopback_denied",
    "local_client.connection_not_local",
    "local_client.connection_path_escapes_workspace",
    "local_client.connection_unreadable",
    "local_client.host_contact_timeout",
    "local_client.host_handover_pending",
    "local_client.service_not_running",
    "local_client.workspace_mismatch",
    "local_web.host_resident_invalid",
]


@dataclass(frozen=True, slots=True)
class HostContact:
    """One local Host decision. A returned exchange belongs to the caller."""

    status: Literal["SERVING", "RETIRED", "ABSENT", "OCCUPIED", "REFUSED"]
    record: dict[str, str] | None = field(default=None, repr=False)
    exchange: http.client.HTTPConnection | None = None
    failure_code: HostContactFailure | None = None
    host: dict[str, object] | None = None
    workbench: object = field(default=None, repr=False)
    other_build: bool = False

    @property
    def serving(self) -> tuple[dict[str, str], http.client.HTTPConnection] | None:
        """The serving endpoint and its exchange, when this caller opened one."""
        if self.status == "SERVING" and self.record is not None and self.exchange is not None:
            return self.record, self.exchange
        return None


def host_contact_failure(contact: HostContact) -> HostContactFailure:
    """Keep the contact refusal, or name the absent Host."""
    return contact.failure_code or "local_client.service_not_running"


def confirm_host_activity(contact: HostContact, provenance: Mapping[str, str]) -> HostContact:
    """Use the selected connection for the launcher's Activity proof."""
    serving = contact.serving
    if serving is None:
        return contact
    record, exchange = serving
    try:
        exchange.request(
            "POST",
            OPERATIONS_PATH,
            body=request_bytes({"operation": "ACTIVITY_LIST", "limit": 1}),
            headers={**_headers(record), **provenance},
        )
        response = exchange.getresponse()
        body = json.loads(response.read())
        observer = body.get("observer") if isinstance(body, dict) else None
        host = observer.get("host") if isinstance(observer, dict) else None
        if response.status != 200 or not isinstance(host, dict):
            raise ValueError("local_client.connection_unreadable")
        pid, since = host.get("pid"), host.get("started_at")
        if (
            body.get("workspace_id") != record["workspace_id"]
            or host.get("instance") != record["instance"]
            or type(pid) is not int
            or pid <= 0
            or not isinstance(since, str)
            or datetime.fromisoformat(since).tzinfo is None
        ):
            raise ValueError("local_client.connection_unreadable")
        profile = {key: host.get(key) for key in ("instance", "pid", "started_at", "memory")}
        return HostContact("SERVING", record, host=profile, workbench=body.get("workbench"))
    except (KeyError, OSError, TypeError, ValueError, http.client.HTTPException):
        return HostContact("REFUSED", failure_code="local_client.connection_unreadable")
    finally:
        exchange.close()


def _contact_record(path: Path, workspace: Path) -> dict[str, str] | None:
    record = read_host_endpoint(path)
    if record is not None and resolved_path(record["workspace"]) != path_spelling(workspace):
        raise ValueError("local_client.workspace_mismatch")
    return record


def _current_build(record: Mapping[str, str]) -> bool:
    return matches_host_build(
        record.get("build_version"), record.get("build_code"), record.get("build_stamp")
    )


def _observe_named(path: Path, workspace: Path, timeout: float) -> HostContact:
    return _observe_record(_contact_record(path, workspace), timeout)


def _observe_record(record: dict[str, str] | None, timeout: float) -> HostContact:
    if record is None:
        return HostContact("ABSENT")
    exchange = _connect(record, timeout)
    return (
        HostContact("ABSENT", record)
        if exchange is None
        else HostContact("SERVING", record, exchange)
    )


def _other_build_contact(
    record: dict[str, str],
    exchange: http.client.HTTPConnection,
    *,
    workspace_key: str | None = None,
) -> HostContact:
    if _confirmed(record, exchange, workspace_key=workspace_key):
        exchange.close()
        return HostContact(
            "OCCUPIED",
            record,
            failure_code="data_layer.host_running",
            other_build=True,
        )
    return HostContact("REFUSED", failure_code="local_client.connection_unreadable")


def connect_current_host(
    workspace: Path | None,
    timeout: float,
    *,
    mode: Literal["describe", "discover", "late", "observe", "retire", "start", "held"] = "observe",
    root: Path | None = None,
    current_only: bool = False,
) -> HostContact:
    """Read, attach to, or hand over one workspace on its resolved data root.

    Only a start-capable caller may retire a predecessor, and one that `leaves_hosts` finds the
    workspace occupied by it instead. Once a predecessor has
    answered, reread the current endpoint before asking the root lease to admit
    a start. After a launch attempt, read the winner once regardless of exit code.
    """
    try:
        workspace = None if workspace is None else workspace.resolve()
        if mode in {"discover", "late"} and workspace is not None and root is None:
            root, _ = resolve_workspace_data_root(recorded_data_root(workspace))
        root = (data_root() if root is None else root).resolve()
        if workspace is None or mode == "held":
            return _root_contact(root, workspace, timeout)
        path = endpoint_path(root, workspace)
        selected = path
        record = _contact_record(path, workspace)
        if record is None and (prefixed := _prefixed_endpoint_path(root, workspace)) not in {
            None,
            path,
        }:
            assert prefixed is not None
            selected, record = prefixed, _contact_record(prefixed, workspace)
        if mode == "describe":
            if record is None or (current_only and not _current_build(record)):
                return HostContact("ABSENT")
            return HostContact("SERVING", record)

        named = _observe_record(record, timeout)
        found = named.serving
        if mode in {"discover", "late"}:
            if found is None:
                return named
            record, exchange = found
            if mode == "late" and host_ended(workspace, instance=record["instance"]) is not None:
                exchange.close()
                return HostContact("ABSENT", record)
            return _discover_host(record, exchange)
        may_start = mode in {"retire", "start"} and configured_residency() is not None
        if may_start:
            not_returning(root)
        may_retire = may_start and not leaving_hosts()
        pending = named.record
        if found is None and may_start:
            legacy = legacy_endpoint_path(root, workspace)
            prior = _observe_named(legacy, workspace, timeout)
            pending = pending or prior.record
            found = prior.serving
            if found is not None and not may_retire:
                return _other_build_contact(*found, workspace_key=legacy.stem)
            if found is not None:
                return _after_retirement(root, path, workspace, timeout, mode, legacy, found)

        if found is not None:
            record, exchange = found
            try:
                if _current_build(record):
                    return HostContact("SERVING", record, exchange)
            except BaseException:
                exchange.close()
                raise
            if may_retire:
                return _after_retirement(root, path, workspace, timeout, mode, selected, found)
            if mode in {"retire", "start"} and not may_start:
                exchange.close()
                return HostContact("REFUSED", failure_code=HOST_RESIDENT_INVALID)
            return _other_build_contact(record, exchange)

        if mode == "observe" and named.record is None:
            legacy = legacy_endpoint_path(root, workspace)
            previous = _observe_named(legacy, workspace, timeout).serving
            if previous is not None:
                return _other_build_contact(*previous, workspace_key=legacy.stem)

        if may_start and host_lease_held(root):
            deadline = monotonic() + min(timeout, HOST_STOP_SECONDS)
            departing = pending["instance"] if pending is not None else None
            return _after_handover(root, path, workspace, timeout, mode, departing, deadline)
        if mode == "start":
            if not may_start:
                return HostContact("REFUSED", failure_code=HOST_RESIDENT_INVALID)
            return _after_start(root, path, workspace, timeout)
        return named
    except (DataRootInvalid, HostStartRefusal):
        raise
    except TimeoutError:
        return HostContact("REFUSED", failure_code=CONTACT_TIMEOUT)
    except (KeyError, OSError, TypeError, ValueError, http.client.HTTPException) as error:
        match str(error):
            case (
                "local_client.codex_loopback_denied"
                | "local_client.connection_path_escapes_workspace"
                | "local_client.connection_not_local"
                | "local_client.workspace_mismatch"
            ) as code:
                return HostContact("REFUSED", failure_code=code)
        return HostContact("REFUSED", failure_code="local_client.connection_unreadable")


def _discover_host(
    record: dict[str, str],
    exchange: http.client.HTTPConnection,
) -> HostContact:
    """Keep the discovery request passive and prove it on the selected endpoint."""
    try:
        exchange.request(
            "POST",
            OPERATIONS_PATH,
            body=request_bytes(
                {"operation": "OPERATION_LIST", "schema_operation": "WORKSPACE_SHOW"}
            ),
            # This discovery probe displays no answer and cannot spend a Session's first offer.
            headers=_headers(record),
        )
        response = exchange.getresponse()
        body = json.loads(response.read())
        if (
            response.status != 200
            or not isinstance(body, dict)
            or body.get("status") == "REFUSED"
            or body.get("refused")
        ):
            return HostContact("REFUSED", failure_code="local_client.connection_unreadable")
        return HostContact("SERVING", record)
    finally:
        exchange.close()


def _after_retirement(
    root: Path,
    path: Path,
    workspace: Path,
    timeout: float,
    mode: str,
    old_path: Path,
    previous: tuple[dict[str, str], http.client.HTTPConnection],
) -> HostContact:
    record, exchange = previous
    workspace_key = old_path.stem if old_path == legacy_endpoint_path(root, workspace) else None
    contact_deadline = monotonic() + timeout
    try:
        deadline = _retire(record, exchange, timeout, workspace_key=workspace_key)
    except ValueError:
        remaining = contact_deadline - monotonic()
        if remaining <= 0 or (probe := _connect(record, remaining)) is None:
            raise
        return _other_build_contact(record, probe, workspace_key=workspace_key)
    return _after_handover(root, path, workspace, timeout, mode, record["instance"], deadline)


def _after_handover(
    root: Path,
    path: Path,
    workspace: Path,
    timeout: float,
    mode: str,
    departing: str | None,
    deadline: float,
) -> HostContact:
    holder = _wait_for_handover(root, workspace, departing, deadline)
    if holder.status != "ABSENT":
        transport = getattr(holder.exchange, "sock", None)
        if holder.status == "SERVING" and isinstance(transport, _DeadlineSocket):
            transport.deadline = (
                monotonic() + timeout
            )  # the command on the proved socket owns its own budget
        return holder
    replacement = _read_winner(path, workspace, timeout)
    if replacement.status != "ABSENT":
        return replacement
    if mode == "start":
        return _after_start(root, path, workspace, timeout)
    return HostContact("RETIRED")


def _read_winner(path: Path, workspace: Path, timeout: float) -> HostContact:
    named = _observe_named(path, workspace, timeout)
    found = named.serving
    if found is None:
        return named
    record, exchange = found
    try:
        if _current_build(record):
            return HostContact("SERVING", record, exchange)
    except BaseException:
        exchange.close()
        raise
    return _other_build_contact(record, exchange)


def _after_start(root: Path, path: Path, workspace: Path, timeout: float) -> HostContact:
    started = start_host(workspace)
    winner = _read_winner(path, workspace, timeout)
    if started is not HostStartOutcome.REFUSED or winner.status != "ABSENT":
        return winner
    return _root_contact(root, workspace, timeout, checked=path)


def _refused_before_dispatch(status: int, response: dict[str, object]) -> bool:
    return (
        status in {403, 404, 413}
        or response.get("cli") == "local"
        or response.get("failure_code") == "local_client.request_invalid"
    )


def workspace_absent(workspace: Path) -> bool:
    """Only a missing path is absent. Existing or inaccessible paths keep their owner's checks."""
    try:
        workspace.stat()
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        return False
    return False


def invoke(
    argv: list[str], *, bind_data_root: Callable[[Path], object] | None = None
) -> int | None:
    """Print the Host's bytes and return its exit code, or select the full CLI. A uv-launched
    command is sent too: the Host names its command from the settings it carries
    (`project_layout.command_prefix`), as the full CLI would in the caller's shell."""
    try:
        cwd = Path.cwd()
        selected = select(argv, cwd)
        if selected is None or (selected.workspace is None and not _agent()):
            return None  # only an agent session's binding names a workspace left out
        if (
            selected.starts
            and (workspace := selected.workspace) is not None
            and workspace_absent(workspace)
        ):
            return None  # the full CLI names the missing folder and offers the same request
        if bind_data_root is not None:
            if selected.workspace is None:
                return None  # the full CLI resolves and validates an agent's workspace binding
            if selected.starts:
                bind_data_root(selected.workspace)
        serving = _serving(selected)
    except (DataRootInvalid, HostStartRefusal):
        raise
    except (AttributeError, KeyError, OSError, RuntimeError, TypeError, ValueError):
        return None
    if serving is None:
        return None
    return send(
        *serving, argv, cwd, Path(serving[0]["workspace"]).resolve(), chinese=selected.chinese
    )


def _agent() -> bool:
    return any(agent_session_values(process_config().public).values())


def send(
    record: Mapping[str, str],
    exchange: http.client.HTTPConnection,
    argv: list[str],
    cwd: Path,
    workspace: Path,
    *,
    chinese: bool = False,
) -> int | None:
    """Send one command to the Host `record` names over `exchange`, print its bytes and return
    its exit code; None when the Host refused it before dispatch (the full CLI answers)."""
    body = request_bytes(
        {
            "operation": CLI_OPERATION,
            "argv": argv,
            "cwd": str(cwd),
            "stdin": None,  # Admitted one-response forms consume no input.
            "streams": _styles(chinese=chinese),
            "environment": caller_settings(),
        }
    )
    if len(body) > MAXIMUM_REQUEST_BODY_BYTES:
        exchange.close()
        return None
    headers = _headers(record)
    try:
        try:
            exchange.request("POST", OPERATIONS_PATH, body=body, headers=headers)
        except http.client.NotConnected:  # the proven connection ended before any byte left
            return None
        response = exchange.getresponse()
        answer = json.loads(response.read())
        if not isinstance(answer, dict):
            raise ValueError(DELIVERY_LOST)
        if _refused_before_dispatch(response.status, answer):
            return None
        code = answer["exit"]
        if response.status != 200 or answer.get("cli") != "complete" or type(code) is not int:
            raise ValueError(DELIVERY_LOST)
        stdout = base64.b64decode(answer["stdout"], validate=True)
        stderr = base64.b64decode(answer["stderr"], validate=True)
    except (KeyError, OSError, TypeError, ValueError, http.client.HTTPException) as error:
        raise DeliveryLost(
            delivery_loss(workspace, instance=record["instance"]),
            workspace,
            getattr(exchange, "timeout", DEFAULT_HTTP_WAIT_SECONDS),
        ) from error
    finally:
        exchange.close()
    streams = (sys.stdout, sys.stderr)  # noqa: TID251  # write the returned console bytes
    for output, data in zip(streams, (stdout, stderr), strict=True):
        if data:
            output.buffer.write(data)
            output.flush()
    return code
