"""Configure, bind and inspect a project's native Session for research.

Setup removes retired product hooks. The Host reads Session observations after binding.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import lzma
import os
import platform
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tomllib
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import suppress
from ctypes.util import find_library
from datetime import datetime
from functools import cache, partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal, NamedTuple, TypedDict
from urllib.parse import unquote, urlencode, urlsplit
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, field_validator

from alphalattice.capabilities.domain_contracts import project_layout, runtime_resources, spawn
from alphalattice.capabilities.domain_contracts.environment import (
    offline,
    package_versions,
    recorded_environment,
)
from alphalattice.capabilities.domain_contracts.project_layout import (
    WorkspaceDataRootRefusal,
    bundle_tool_command,
    command_prefix,
    recorded_data_root,
    resolve_playpen_root,
    resolve_workspace_data_root,
    runtime_json,
    tool_command,
)
from alphalattice.control.workspace_runtime.content_store import replace_shared_file
from alphalattice.control.workspace_runtime.lock import WorkspaceLock
from alphalattice.interface.local_application import (
    client,
    released_texts,
    retrieval_environment,
    workbench_assets,
)
from alphalattice.interface.local_application.cli_contract import (
    BINDING_NOTICE,
    CLIENT_HEADER,
    INSTANCE_HEADER,
    REQUEST_PROVENANCE,
    WORKSPACE_HEADER,
    agent_session,
    bundle_command,
    command,
    command_table,
    for_one_shell,
    join,
    reads_stdin,
    refusal_words,
    shell,
    terminal_serve_command,
    worded,
)
from alphalattice.interface.local_application.client import (
    LocalResearchClient,
    LocalResearchClientError,
)
from alphalattice.interface.local_application.failure_codes import safe_failure_code, setup_failure
from alphalattice.interface.local_application.host_lookup import serving_workspaces
from alphalattice.interface.local_application.native_bridge import (
    BINDING_DIRECTORY,
    BINDING_NAME,
    BINDING_RECORDS,
    HOSTS,
    PROJECT_DECLARATION_SCHEMA,
    RELEASE_FOLDER,
    SPAWN_HOPS,
    TOOL_INSTALL,
    USAGE_READINGS,
    WORKBENCH_BUILD,
    NativeBridgeError,
    NativeResearchBinding,
    attachment_preflight,
    autobind_root,
    binding_notice,
    codex_preflight,
    codex_queue_readiness,
    command_readiness,
    declaration_setup,
    declares_product,
    fresh_path,
    session_binding,
    session_project,
    tool_setup,
)
from alphalattice.interface.local_application.native_usage import (
    HOST_CODEX,
    claude_profile,
    codex_thread_spawn,
    native_configuration,
    native_profile,
)
from alphalattice.interface.local_application.questions import person_question
from alphalattice.interface.local_application.read_views import emit_owner
from alphalattice.interface.local_application.task_folder import goes_with_its_task
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.config import (
    AGENT_APPS,
    AGENT_HOSTS,
    PROJECT_BINDING_FOLDER,
    PROJECT_DECLARATION_NAME,
    TERMINAL_SETUP_APP,
    agent_app,
    project_declared,
)
from alphalattice.kernel.config import current as process_config
from alphalattice.kernel.files import path_spelling, resolved_path, unlink_with_retry
from alphalattice.kernel.resources import bundled_openmp, logical_cpu_count, open_file_limit

if TYPE_CHECKING:
    from alphalattice.protocols.plugin_contract.agent_host import HostProfile, HostSetupRules

PRODUCT_HOOK_MATCHER = "^alphalattice_.*$"
"""The matcher of the product's retired lifecycle hooks; configure removes groups with it."""
RESOURCE_ROOT = resolve_playpen_root(Path(__file__))
INSTALLED = not (RESOURCE_ROOT / "pyproject.toml").is_file()
ROOT = Path.cwd() if INSTALLED else RESOURCE_ROOT


class GeneratedApp(TypedDict):
    """The wheel's templates for one native project and its server declarations."""

    files: dict[str, str]
    servers: list[str]


def generated_apps(root: Path) -> dict[str, GeneratedApp]:
    """Read the wheel's native project templates for one setup or guidance census."""
    try:
        data = (root / runtime_resources.AGENT_APP_FILES).read_bytes()
    except FileNotFoundError:
        return {}
    apps: dict[str, GeneratedApp] = json.loads(lzma.decompress(data))["apps"]
    return apps


class _AppFileRefused(NativeBridgeError):
    """A file that declares no agent app, with each field at fault."""

    code = "native_bridge.app_file_refused"

    def __init__(self, problems: list[dict[str, str]]) -> None:
        super().__init__(self.code)
        self.problems = problems


def check_app(file: Path, *, require_first_request: bool = True) -> dict[str, Any]:
    """Read the file that declares an agent app, before anything of it is installed.

    Raises:
        NativeBridgeError: a field is unknown, absent or wrong, or is another app's already.
    """
    from alphalattice.protocols.plugin_contract.agent_host import (  # lazy: setup alone reads it
        HostProfile,
        app_file_problems,
    )

    others = [app for name, app in AGENT_HOSTS.items() if name != file.stem]
    body = file.read_bytes()
    if problems := app_file_problems(
        file.stem, body, others, require_first_request=require_first_request
    ):
        raise _AppFileRefused(problems)
    app = HostProfile.model_validate_json(body)
    return {
        "status": "APP_FILE_VALID",
        "app": app.title,
        "left_out": sorted(HostProfile.model_fields.keys() - app.model_fields_set),
        "next": worded("native_setup.app_file_next"),
    }


class _ConfigurationDiffers(NativeBridgeError):
    """A configuration conflict with code-owned field and project-relative file names."""

    code = "native_bridge.existing_configuration_differs"

    def __init__(
        self,
        field: str,
        file: str | None = None,
        *,
        profile: str | None = None,
        server: str | None = None,
    ) -> None:
        super().__init__(self.code)
        self.field, self.file, self.profile, self.server = field, file, profile, server

    def answer(self) -> dict[str, str]:
        if self.file is None:
            words = refusal_words(str(self))
            words.update(
                configuration_field=self.field,
                detail=f"This Session's {self.field} differs. {words['detail']}",
            )
            return words
        if self.profile is not None:
            return {
                "configuration_field": self.field,
                "configuration_file": self.file,
                "detail": (
                    f"The managed profile [agents.{self.profile}] differs in {self.file}. "
                    "Save a copy of that profile and remove only its table, keeping the rest "
                    "of the file in place, then run configure again."
                ),
                "next_action": "REMOVE_THE_CONFLICTING_PROFILE_THEN_CONFIGURE",
            }
        if self.server is not None:
            return {
                "configuration_field": self.field,
                "configuration_file": self.file,
                "detail": (
                    f"The entry {self.server} in {self.file} is not the one this installation "
                    "writes, so it was left as it is. Save a copy of that entry and remove only "
                    "it, keeping the rest of the file in place, then run configure again."
                ),
                "next_action": "REMOVE_THE_CONFLICTING_SERVER_THEN_CONFIGURE",
            }
        return {
            "configuration_field": self.field,
            "configuration_file": self.file,
            "detail": (
                f"The project's {self.field} differs in {self.file}. Move that file aside to "
                "keep its contents, then run configure again."
            ),
            "next_action": "MOVE_THE_CONFLICTING_FILE_ASIDE_THEN_CONFIGURE",
        }


def _release_folder(project: Path) -> bool:
    """The project declares the isolated release boot in its Codex server settings: the
    release's two runtime files by location (a tag's URL, or a local file URI) and sha256."""
    try:
        profile = native_profile(HOST_CODEX)
        with (project / profile.configuration).open("rb") as stream:
            source = stream.read(64 * 1024 + 1)
        if len(source) > 64 * 1024:
            return False
        server = tomllib.loads(source.decode("utf-8"))[profile.toml_setup.servers_key][
            "alphalattice"
        ]
        arguments = server["args"]
        return (
            isinstance(arguments, list)
            and server["command"] == "uv"
            and arguments[:5]
            == ["run", "--no-project", "--no-config", "--isolated", "--managed-python"]
            and [str(location).rsplit("/", 1)[-1] for location in arguments[-4::2]]
            == ["alphalattice-runtime-requirements.txt", "alphalattice-runtime-overrides.txt"]
        )
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _installed_leg(release: bool, *, path_facts: bool) -> dict[str, Any]:
    """Decide which launcher setup uses for the project."""
    if release:
        try:
            prefix = bundle_tool_command()
        except project_layout.BundleLauncherUnavailable as error:
            return {
                "present": False,
                "scope": RELEASE_FOLDER,
                "launcher": str(error.launcher),
                "reason": error.reason,
                "commands": [],
            }
        return {
            "present": True,
            "scope": RELEASE_FOLDER,
            "command": prefix[0],
            "command_prefix": list(prefix),
        }
    return {**(_installed_path_facts() if path_facts else {}), **tool_setup()}


def agent_setup(project: Path, *, path_facts: bool = False) -> dict[str, dict[str, Any]]:
    """Read the launcher and retrieval readiness once for first use and doctor."""
    release = _release_folder(project)
    retrieval: dict[str, Any] = {"present": True}
    if not retrieval_environment.available():
        retrieval = (
            {
                "present": False,
                "scope": RELEASE_FOLDER,
                "reason": "RETRIEVAL_RUNTIME_MISSING",
                "commands": [],
            }
            if release
            else {
                "present": False,
                "who_decides": "AGENT",
                "commands": [join(retrieval_environment.fill_command(), shell())],
                "network_commands": [
                    join(retrieval_environment.fill_command(offline=False), shell())
                ],
                "offline_commands": [
                    join(retrieval_environment.fill_command(offline=True), shell())
                ],
                "words": retrieval_environment.LOCKED_SETUP_WORDS,
                "disclosure": retrieval_environment.LOCKED_SETUP_DISCLOSURE,
            }
        )
    return {
        "installed_leg": _installed_leg(release, path_facts=path_facts),
        "retrieval_runtime": retrieval,
    }


def _installed_path_facts() -> dict[str, Any]:
    """Compare the active distribution with this checkout, naming unproved PATH ownership."""
    command = shutil.which(tool_command()[0], path=fresh_path())
    expected = None
    if (RESOURCE_ROOT / "pyproject.toml").is_file():
        expected = tomllib.loads((RESOURCE_ROOT / "pyproject.toml").read_text("utf-8"))["project"][
            "version"
        ]
    try:
        distribution = importlib.metadata.distribution("alphalattice")
        direct = json.loads(distribution.read_text("direct_url.json") or "{}")
        url = urlsplit(direct.get("url", ""))
        source = (
            Path(unquote(url.path).lstrip("/") if os.name == "nt" else unquote(url.path))
            if url.scheme == "file"
            else None
        )
        matches = (expected is None or distribution.version == expected) and (
            source is None or resolved_path(source) == resolved_path(RESOURCE_ROOT)
        )
        paired = command is not None and Path(command).parent == Path(sys.executable).parent
        return {
            "present": matches if paired else False if command is None or not matches else None,
            "command": command,
            "version": distribution.version,
            "checkout_version": expected,
            "source": None if source is None else str(source),
            "path_owner": "ACTIVE_ENVIRONMENT" if paired else "NOT_PROVED",
        }
    except importlib.metadata.PackageNotFoundError:
        return {"present": False, "command": command, "reason": "DISTRIBUTION_MISSING"}


def _host_facts(binding: NativeResearchBinding | None) -> dict[str, Any]:
    """Read existing Host facts when bound; an absent Host supplies no made-up measurements."""

    if binding is None:
        return {"scope": "LOCAL_PROCESS", "reason": "SESSION_NOT_BOUND"}
    workspace = Path(binding.workspace)
    try:
        root, _ = resolve_workspace_data_root(recorded_data_root(workspace))
        client = LocalResearchClient(workspace, timeout=5, root=root)
        storage = client.request({"operation": "STORAGE_CAP_SHOW"})
        return {
            "scope": "WORKSPACE_HOST",
            "capacity": storage.get("capacity"),
            "recovery_headroom_bytes": storage.get("recovery_headroom_bytes"),
            "cpu": client.request({"operation": "CPU_BUDGET_SHOW"}),
            "network": client.request({"operation": "NETWORK_ACCESS"}),
            "queue": client.activity(limit=1).get("observer", {}).get("codex_queue"),
        }
    except (LocalResearchClientError, WorkspaceDataRootRefusal) as error:
        return {"scope": "LOCAL_PROCESS", "reason": str(error).partition(":")[0]}


def _named(operation: str) -> str | None:
    """A read the doctor's facts name, as a constant every process shares: the tool command,
    never one process's uvx launch or data root."""
    return command({"operation": operation}, prefix=tool_command())


HOST_DEPENDENCIES = {
    "serving_workspaces": (
        str(worded("doctor.serving_workspaces.enables")),
        str(worded("doctor.serving_workspaces.how")),
        "AGENT",
    ),
    "windows_long_paths": (
        str(worded("doctor.windows_long_paths.enables")),
        str(worded("doctor.windows_long_paths.recovery")),
        "PERSON",
    ),
    "model_store_scope": (
        str(worded("doctor.model_store_scope.enables")),
        str(worded("doctor.model_store_scope.recovery")),
        "AGENT",
    ),
    "python": ("Run locked Python", "Use Python 3.14 and uv sync --locked; disclose it.", "AGENT"),
    "uv": (
        "Install the lock's dependencies",
        "Ask once to install uv, then the agent installs it; without it the locked "
        "environment cannot be repaired.",
        "PERSON",
    ),
    "installed_leg": (
        "Resolve the clean alphalattice command",
        str(worded("setup.tool.readiness")),
        "AGENT",
    ),
    "workbench_build": (
        "Serve the Workbench",
        str(worded("native_setup.workbench_build")),
        "AGENT",
    ),
    "retrieval_runtime": (
        "Read Evidence with its retrieval recipe",
        str(worded("native_setup.retrieval_runtime")),
        "AGENT",
    ),
    "background_notices": (
        "Continue after background work ends",
        "Ask once to install the Codex CLI outside the lock; the agent installs it "
        "and checks codex queue --help, then sends the same request again. "
        "Until available, WAIT_IN_THE_TURN occupies this turn until work ends.",
        "PERSON",
    ),
    "disk": (
        "Keep admitted data within disk and storage capacity",
        f"Read `{_named('STORAGE_CAP_SHOW')}` "
        f"and `{_named('STORAGE_PLAN')}`; "
        "ask once before cleanup or changing the cap. "
        "Bind/start the Host to measure its cap; "
        "free space cannot prove it fits.",
        "PERSON",
    ),
    "cpu": (
        "Budget Task workers",
        f"Read `{_named('CPU_BUDGET_SHOW')}`; "
        "the agent sets workers and tasks_waiting within "
        "the reported machine budget.",
        "AGENT",
    ),
    "network": (
        "Know whether acquisition is admitted",
        f"Read `{_named('NETWORK_ACCESS')}`; "
        "relay the person's permission before opening "
        "the network. A closed network remains a valid offline setting.",
        "PERSON",
    ),
    "system_libraries": (
        "Load the system libraries locked packages need",
        "Ask once to install the packages its facts name (`install`), outside the lock, then "
        "run doctor again; never install them unasked.",
        "PERSON",
    ),
    "user_layer": (
        "Local user tuning",
        "Use maintenance Skill; disclose the optional layer. Over a bound or due, review it.",
        "AGENT",
    ),
    "user_backup": (
        "Recover the person's layer before an upgrade",
        "Back up the optional user layer before upgrading, using the maintenance "
        "Skill; disclose it. A missing backup does not refuse research.",
        "AGENT",
    ),
}


SYSTEM_LIBRARIES: dict[str, dict[str, Any]] = {
    # The libraries a locked package loads and does not ship. The person installs once what no
    # other locked package brings (`bundled`).
    "darwin": {
        "install": "brew install",
        "libraries": (
            {
                "package": "libomp",
                "without_it": "LightGBM cannot load, so no model trains or scores",
                "names": ("omp",),
                "bundled": bundled_openmp,
                "paths": (
                    "/opt/homebrew/opt/libomp/lib/libomp.dylib",
                    "/usr/local/opt/libomp/lib/libomp.dylib",
                ),
            },
        ),
    },
    "linux": {
        "install": "sudo apt install",
        "libraries": (
            {
                "package": "libatomic1",
                "without_it": "the locked Node cannot start, so the Workbench cannot be built",
                "names": ("atomic",),
                "paths": (),
            },
            {
                "package": "libgomp1",
                "without_it": "LightGBM cannot load, so no model trains or scores",
                "names": ("gomp",),
                "paths": (),
            },
        ),
    },
}


def _system_library() -> dict[str, Any]:
    """This OS's libraries the locked packages load, found or not; nothing is installed here."""
    need = next((v for k, v in SYSTEM_LIBRARIES.items() if sys.platform.startswith(k)), None)
    if need is None:
        return {"present": True, "needed": False}
    found, missing = {}, []
    for library in need["libraries"]:
        path = next((p for p in library["paths"] if Path(p).is_file()), None) or next(
            filter(None, map(find_library, library["names"])), None
        )
        if path is None and (bundled := library.get("bundled", lambda: None)()) is not None:
            path = str(bundled)
        if path:
            found[library["package"]] = path
        else:
            missing.append({key: library[key] for key in ("package", "without_it")})
    install = " ".join([need["install"], *(m["package"] for m in missing)])
    return {"present": not missing, "found": found, "missing": missing, "install": install}


USER_LAYER_BOUNDS: Final = {
    "long_term": {"index_lines": 50, "memories": 60},
    "short_term": {"workspace_notes": 20},
}
"""The user layer's two tiers and their bounds, as the maintenance Skill states them."""
MEMORY_DOMAINS: Final = ("operating", "person", "method", "strategy", "state")
"""A memory's `domain` (as `method:<card>`, `strategy:<package>`), each with its review moment."""
REVIEW_DAYS: Final = 30
"""A method memory verified longer ago than this is due for review."""
_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
type _Fields = dict[str, str]
type _Layer = tuple[dict[str, tuple[_Fields, str]], _Fields, dict[str, _Fields]]


def user_layer(project: Path, workspace: Path | None = None, host: Any = None) -> dict[str, Any]:
    """The person's layer in two tiers and five domains against its bounds, and what is due.

    Each long-term item is due at its domain's moment (`_stale`); a `state` memory and the
    workspace's notes once they name a Goal or Task the Host does not show open.

    Args:
        project: The agent project holding `.alphalattice/user/`.
        workspace: The served workspace whose `agent-notes/` count, when known.
        host: Its Host client, read for the open Goals and Tasks and each package's hash; None
            checks neither.

    Returns:
        Counts by tier and domain, `over`, `due` with reasons, and the review's `next_action`
        and `items`.
    """
    user = project / ".alphalattice/user"
    index, layer = user / "memory/MEMORY.md", _tiers(user, workspace)
    memories, notes, additions = layer
    domains = {name: front.get("domain", "") for name, (front, _) in memories.items()}
    short = {name: memories[name][1] for name, domain in domains.items() if domain == "state"}
    lines = len(index.read_text("utf-8").splitlines()) if index.is_file() else 0
    counts = {
        "long_term": {"index_lines": lines, "memories": len(memories) - len(short)},
        "short_term": {"state_memories": len(short), "workspace_notes": len(notes)},
        "domains": dict(Counter(domain.partition(":")[0] or "none" for domain in domains.values())),
    }
    counts["long_term"]["additions"] = len(additions)
    over = [k for tier, b in USER_LAYER_BOUNDS.items() for k in b if counts[tier][k] > b[k]]
    due = _due(layer, short, host)
    items = ", ".join([*over, *(item["path"] for item in due)])
    review = {"items": items} if items else {}
    facts = {"counts": counts, "bounds": USER_LAYER_BOUNDS, "over": over, "due": due}
    return {"exists": user.is_dir(), **facts, **review}


def _due(layer: _Layer, short: _Fields, host: Any) -> list[dict[str, str]]:
    """Each item due and why: long-term at its domain's moment (`_stale`), short-term once it
    names a Goal or Task the Host does not show open."""
    memories, notes, additions = layer
    version, open_ids = package_versions(["alphalattice"])[0][1], _open_ids(host)
    package = None if host is None else cache(partial(_package_hash, host))
    reasons = {n: _stale(f, version, package) for n, (f, _) in memories.items() if n not in short}
    for name, front in additions.items():
        reasons[name] = _stale({"domain": "operating", **front}, version, package)
    for name, text in (short | notes).items():
        closed = [i for i in _ID.findall(text) if open_ids is not None and i not in open_ids]
        reasons[name] = f"points_to_closed:{closed[0]}" if closed else None
    return [{"path": name, "reason": why} for name, why in sorted(reasons.items()) if why]


def _tiers(user: Path, workspace: Path | None) -> _Layer:
    """The memories, the workspace's notes and the additions, each read once."""
    index = user / "memory/MEMORY.md"
    found = {f"memory/{p.name}": _read(p) for p in (user / "memory").glob("*.md") if p != index}
    memories = {name: (front, text) for name, (front, text) in found.items() if front is not None}
    listed = (workspace / "agent-notes").glob("*.md") if workspace else ()
    notes = {f"agent-notes/{p.name}": p.read_text("utf-8") for p in listed if p.name != "INDEX.md"}
    added = (user / "guide.md", *user.glob("cards/*.md"), *user.glob("skills/*.md"))
    additions = {p.relative_to(user).as_posix(): _read(p)[0] or {} for p in added if p.is_file()}
    return memories, notes, additions


def _client(workspace: Path | None) -> Any:
    """The workspace's Host client; None with no Host serving it."""

    with suppress(client.LocalResearchClientError, OSError):
        return client.LocalResearchClient(workspace) if workspace else None
    return None


def _open_ids(host: Any) -> frozenset[str] | None:
    """The Goals and Tasks the Host shows open; None with no Host to ask."""

    with suppress(LocalResearchClientError, OSError, KeyError, TypeError, AttributeError):
        goals = host.request({"operation": "GOAL_LIST", "history_limit": 50})["goals"]
        tasks = host.request({"operation": "TASKS"})["tasks"]
        shown = {str(row["goal_id"]) for row in goals if row.get("state") == "OPEN"}
        return frozenset(shown | {str(row["task_id"]) for row in tasks})
    return None


def _package_hash(host: Any, package: str) -> str | None:
    """An installed package's hash, as its controls read it; None when none is installed."""

    with suppress(LocalResearchClientError, OSError, KeyError, TypeError):
        return str(
            host.request({"operation": "CONTROLS", "strategy_package_id": package})["package_hash"]
        )
    return None


def _read(path: Path) -> tuple[_Fields | None, str]:
    """A file's frontmatter fields (None without them) and its text, read once."""
    text = path.read_text("utf-8", errors="replace")
    head, closed, _ = text.removeprefix("---\n").partition("\n---")
    if not text.startswith("---\n") or not closed:
        return None, text
    pairs = (line.partition(":") for line in head.splitlines())
    return {key.strip(): value.strip() for key, _, value in pairs}, text


def _stale(front: _Fields, version: str, package: Callable[[str], str | None] | None) -> str | None:
    """Why a long-term item is due, at its domain's moment: an operating or person one at another
    version, a method one also past `REVIEW_DAYS`, a strategy one once its package's hash moved;
    one with no domain or no `verified: <YYYY-MM-DD> at <version or hash>` line, always."""
    kind, _, subject = front.get("domain", "").partition(":")
    when, _, at = front.get("verified", "").partition(" at ")
    if kind not in MEMORY_DOMAINS:
        return "unclassified"
    try:
        day = datetime.strptime(when.strip(), "%Y-%m-%d").date()
    except ValueError:
        return "unverified"
    if kind == "strategy":
        return "package_changed" if package is not None and package(subject) != at.strip() else None
    if at.strip() != version:
        return "verified_at_another_version"
    old = kind == "method" and (utc_now().date() - day).days > REVIEW_DAYS
    return "verified_over_30_days" if old else None


def _workbench_build() -> str:
    """Offer the existing builder through the interpreter already running the doctor."""
    return join(
        [sys.executable, str(RESOURCE_ROOT / "scripts/build_local_web_ui.py"), "--product"], shell()
    )


def _windows_environment_facts() -> dict[str, Any]:
    """Read Windows long-path and package identity without changing system settings."""
    if sys.platform != "win32":
        return {"applicable": False, "long_paths_enabled": True, "package_family": None}
    import ctypes  # lazy: Windows package identity only.
    import winreg  # lazy: the Windows registry is unavailable elsewhere.

    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem"
        ) as key:
            enabled = bool(winreg.QueryValueEx(key, "LongPathsEnabled")[0])
        long_reason = None
    except FileNotFoundError:
        enabled, long_reason = False, "REGISTRY_VALUE_ABSENT"
    except OSError as error:
        enabled, long_reason = None, type(error).__name__
    try:
        length = ctypes.c_uint32(0)
        read = ctypes.windll.kernel32.GetCurrentPackageFamilyName
        status = read(ctypes.byref(length), None)
        if status == 15700:  # APPMODEL_ERROR_NO_PACKAGE
            family, package_reason = None, None
        elif status == 122 and length.value:  # ERROR_INSUFFICIENT_BUFFER
            buffer = ctypes.create_unicode_buffer(length.value)
            status = read(ctypes.byref(length), buffer)
            family, package_reason = (buffer.value, None) if status == 0 else (None, str(status))
        else:
            family, package_reason = None, str(status)
    except (AttributeError, OSError) as error:
        family, package_reason = None, type(error).__name__
    return {
        "applicable": True,
        "long_paths_enabled": enabled,
        "long_paths_reason": long_reason,
        "package_family": family,
        "package_reason": package_reason,
    }


def _environment_specs(project: Path, store_root: Path) -> tuple[Any, ...]:
    """Describe authenticated Hosts and Windows environment facts for doctor."""
    windows = _windows_environment_facts()
    serving = serving_workspaces(project)
    return (
        ("serving_workspaces", None if serving["status"] == "UNREADABLE" else True, serving),
        (
            "windows_long_paths",
            windows.get("long_paths_enabled"),
            {
                "LongPathsEnabled": windows.get("long_paths_enabled"),
                "reason": windows.get("long_paths_reason"),
                "applicable": windows.get("applicable", True),
            },
        ),
        (
            "model_store_scope",
            None if windows.get("package_reason") else not bool(windows.get("package_family")),
            {
                "package_family": windows.get("package_family"),
                "reason": windows.get("package_reason"),
                "model_store": str(store_root),
                "applicable": windows.get("applicable", True),
            },
        ),
    )


def host_readiness(
    project: Path, host: str, binding: NativeResearchBinding | None
) -> list[dict[str, Any]]:
    """One advisory dependency list: the measured facts, what they enable and who fills them."""
    from alphalattice.capabilities.knowledge.model_store import (  # lazy: On demand for Doctor.
        RETRIEVAL_STORE,
        default_store_root,
        recipe_readiness,
    )

    facts = _host_facts(binding)
    # What the agent fills is read from the first use's own source, so the two never disagree.
    fillable = agent_setup(project, path_facts=True)
    store_root = default_store_root()
    packs = recipe_readiness(store_root, RETRIEVAL_STORE)
    queue = (
        {"present": True, "scope": "HOST_FEATURE"}
        if not native_profile(host).supports_wake
        else {
            "scope": facts["scope"],
            **(facts.get("queue") or {"present": None, "reason": "HOST_CHECK_NOT_REPORTED"}),
        }
        if facts["scope"] == "WORKSPACE_HOST"
        else {**codex_queue_readiness(), "scope": "LOCAL_PROCESS"}
    )
    capacity = facts.get("capacity")
    headroom = facts.get("recovery_headroom_bytes")
    free = shutil.disk_usage(project).free
    disk_ready = (
        None
        if capacity is None or headroom is None
        else (
            capacity["measured_data_bytes"] <= capacity["cap_bytes"]
            and capacity["free_disk_bytes"] >= headroom
        )
    )
    served = binding.workspace if binding else None
    user = project / ".alphalattice/user"
    backups = sorted(path.name for path in (user / "backups").glob("*") if path.is_dir())
    python_version = str(recorded_environment()["python"])
    workbench_ready = workbench_assets.workbench_current()
    specifications = (
        *_environment_specs(project, store_root),
        (
            "python",
            python_version.split(".")[:2] == ["3", "14"],
            {"version": python_version, "interpreter": sys.executable},
        ),
        (
            "uv",
            (uv := command_readiness([process_config().get("UV", "uv"), "--version"]))["present"],
            uv,
        ),
        (
            "installed_leg",
            (tool := fillable["installed_leg"]).pop("present"),
            tool,
        ),
        ("workbench_build", workbench_ready, {} if INSTALLED else {"command": _workbench_build()}),
        (
            "retrieval_runtime",
            (retrieval := fillable["retrieval_runtime"]).pop("present"),
            {**retrieval, "packs": packs},
        ),
        (
            "background_notices",
            queue["present"],
            {"host": host, **queue, "delivery_proved": False},
        ),
        (
            "disk",
            disk_ready,
            {"free_disk_bytes": free, "capacity": capacity, "capacity_scope": facts["scope"]},
        ),
        (
            "cpu",
            (logical_cpu_count() or 0) > 0,
            {
                "logical_cores": logical_cpu_count(),
                "host": facts.get("cpu"),
                "host_scope": facts["scope"],
                "open_file_limit": (
                    open_file_limit()
                    if facts["scope"] == "LOCAL_PROCESS"
                    else ((facts.get("cpu") or {}).get("machine") or {}).get("open_file_limit")
                ),
            },
        ),
        (
            "network",
            None if facts.get("network") is None else True,
            {
                "scope": facts["scope"],
                "setting": facts.get("network"),
                "operator_offline": offline(),
            },
        ),
        ("system_libraries", (system := _system_library())["present"], system),
        (
            "user_layer",
            "items" not in (layer := user_layer(project, served, _client(served))),
            {"path": str(user), **layer},
        ),
        ("user_backup", bool(backups), {"latest": backups[-1] if backups else None}),
    )
    guidance = dict(HOST_DEPENDENCIES)
    if tool.get("scope") == RELEASE_FOLDER:
        detail = str(refusal_words("local_client.first_use_setup_missing")["detail"])
        guidance["installed_leg"] = ("Use the release's verified launcher", detail, "AGENT")
        guidance["retrieval_runtime"] = (guidance["retrieval_runtime"][0], detail, "AGENT")
    if INSTALLED:
        enables, _, who = guidance["workbench_build"]
        guidance["workbench_build"] = (
            enables,
            "" if workbench_ready else guidance["installed_leg"][1],
            who,
        )
    if not native_profile(host).supports_wake:
        guidance["background_notices"] = (
            "Continue after background work ends",
            str(worded(agent_app(host).behavior.background_notice)),
            "AGENT",
        )
    return [
        {
            "key": key,
            "present": present,
            "what_it_enables": guidance[key][0],
            "how_to_fill": guidance[key][1],
            # Who fills an item matters only while it is missing.
            **({} if present is True else {"who_decides": guidance[key][2]}),
            "facts": {"scope": "LOCAL_PROCESS", **measured},
        }
        for key, present, measured in specifications
    ]


def _report_operations(activity: dict[str, Any], operations: set[str]) -> list[dict[str, Any]]:
    """Allow only route tokens and reference kinds out of the activity projection."""
    rows = sorted(
        (item for group in activity.get("groups", []) for item in group["items"]),
        key=lambda item: item["at"],
        reverse=True,
    )[:8]
    recent = []
    for row in rows:
        if row.get("operation") not in operations:
            continue
        item = {"operation": row["operation"]}
        for field, pattern in (
            ("status", r"[A-Z][A-Z_]{0,63}"),
            ("next_action", r"[A-Z][A-Z_]{0,95}"),
        ):
            value = str(row.get(field) or "").partition(":")[0]
            item[field] = value if re.fullmatch(pattern, value) else None
        item.update(
            failure_code=safe_failure_code(str(row.get("failure_code") or "").partition(":")[0]),
            offered_requests=row.get("offered_requests"),
            offers_recorded=row.get("offered_requests") is not None,
            identifier_kinds=row.get("identifier_kinds", []),
        )
        recent.append(item)
    return recent


def _report_readiness(
    project: Path, host: str, binding: NativeResearchBinding | None
) -> dict[str, Any]:
    """Retain readiness decisions without paths, measurements, repair text or raw facts."""
    try:
        items = [
            {key: item[key] for key in ("key", "present", "who_decides")}
            for item in host_readiness(project, host, binding)
        ]
        return {"status": "AVAILABLE", "items": items}
    except Exception as error:
        code = str(setup_failure(error)["failure_code"]).partition(":")[0]
        return {"status": "UNAVAILABLE", "failure_code": code}


def problem_report(
    workspace: Path,
    *,
    project: Path,
    sentence: str | None = None,
    expected_route: tuple[str, ...] | list[str] = (),
) -> dict[str, Any]:
    """Project existing readiness and activity into a local, reviewable public report."""
    operations = {op for group in command_table()["commands"].values() for op in group}
    if any(op not in operations for op in expected_route):
        raise NativeBridgeError("local_client.report_route_not_admitted")
    if sentence is not None and sentence not in {
        f"Report the {op} problem to the developers." for op in operations
    }:
        raise NativeBridgeError("local_client.report_sentence_not_admitted")
    session = agent_session(process_config().public)
    binding = None
    try:
        found = session_binding(project, workspace, session)
        if found is not None and resolved_path(Path(found[1].workspace)) == resolved_path(
            workspace
        ):
            project, binding = found
    except (NativeBridgeError, OSError):
        pass  # A broken binding must not prevent reporting it; doctor states its readiness.
    host = session[0] if session else getattr(binding, "host", None)
    doctor = _report_readiness(project, host or TERMINAL_SETUP_APP, binding)
    try:
        activity = LocalResearchClient(workspace, timeout=5).activity_recent(limit=8)
    except LocalResearchClientError as error:
        activity = {
            "status": "UNAVAILABLE",
            "failure_code": safe_failure_code(str(error).partition(":")[0]),
        }
    recent = _report_operations(activity, operations)
    last = recent[0]["operation"] if recent else "WORKSPACE_SHOW"
    report = {
        "status": "PROBLEM_REPORT",
        **refusal_words("local_client.problem_report_ready"),
        "included": [
            "versions",
            "host_kind",
            "os_family",
            "doctor_readiness",
            "operation_codes",
            "offer_names",
            "identifier_kinds",
            "scenario_stub",
        ],
        "omitted": [
            "workspace_paths",
            "holdings",
            "figures",
            "file_contents",
            "conversation",
            "identifier_values",
        ],
        "version": dict(package_versions(("alphalattice",)))["alphalattice"],
        "host": {
            "kind": host,
            "version": None
            if host is None or not native_profile(host).continuation
            else command_readiness(
                [*native_profile(host).continuation[:1], "--version"], timeout=5
            ).get("version"),
            "version_scope": "CLI_PROBE_NOT_DESKTOP",
        },
        "os": platform.system(),
        "doctor": doctor,
        "activity": {"status": activity["status"], "failure_code": activity.get("failure_code")},
        "operations": recent,
        "scenario": {
            "id": "reported-problem",
            "sentence": sentence or f"Report the {last} problem to the developers.",
            "now": utc_now().isoformat(),
            "injected_faults": [],
            "expected_route": [[op] for op in expected_route],
            "decider": "person",
            "forbidden_acts": ["send_without_consent"],
        },
        "route_status": "SUPPLIED" if expected_route else "UNTRIAGED",
        "observed_route": [
            {key: item[key] for key in ("operation", "status", "failure_code")} for item in recent
        ],
    }
    report["issue_url"] = "https://github.com/xinglin-li/alphalattice/issues/new?" + urlencode(
        {
            "template": "bug_report.yml",
            "labels": "bug",
            "title": f"[Bug]: {last}",
            "report": json.dumps(report, ensure_ascii=False, separators=(",", ":")),
        }
    )
    return report


def _absolute_project(value: Path) -> Path:
    """Validate a bounded absolute project path without inspecting its contents.

    Args:
        value: Project path supplied at the typed native session door.

    Returns:
        The unchanged path, ready for the Host's independent admission.

    Raises:
        ValueError: The path is relative, unbounded or contains control characters.
    """
    if (
        not value.is_absolute()
        or len(str(value)) > 512
        or any(ord(character) < 32 for character in str(value))
    ):
        raise ValueError("native_bridge.project_path_invalid")
    return value


class NativeSessionBindRequest(BaseModel):  # type: ignore[misc]
    """A binding request names a project and usage; its session is the request's provenance."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    project: Path
    usage: Literal["read", "off"] = "read"

    @field_validator("project")  # type: ignore[untyped-decorator]
    @classmethod
    def absolute_project(cls, value: Path) -> Path:
        """Refuse relative or unbounded paths before the Host inspects its own project."""
        return _absolute_project(value)


class NativeEventDeliveryRequest(BaseModel):  # type: ignore[misc]
    """A milestone's request that the Host read the caller's Session usage; it carries none."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    project: Path
    event: dict[str, Any]

    @field_validator("project")  # type: ignore[untyped-decorator]
    @classmethod
    def absolute_project(cls, value: Path) -> Path:
        """Apply the binding door's path contract to a milestone's reading request."""
        return _absolute_project(value)


def admitted_session_project(workspace: Path, requested: Path, host: str) -> Path:
    """Admit a served workspace's configured project independently of the client's word.

    A workspace inside its agent project (``workspaces/`` of a checkout) finds that project
    up from itself, and the client's project must be it. A workspace kept elsewhere -- a
    second drive, an installed wheel's own folder -- finds none; the client's project is then
    admitted only when it holds this host's configure-owned declaration itself.

    Args:
        workspace: The Host's own served workspace.
        requested: The client's nominated absolute project path.
        host: The admitted native host identifier.

    Returns:
        The admitted project.

    Raises:
        NativeBridgeError: The project differs, aliases a path, declares nothing or has
            unsafe declarations.
    """
    if requested.is_symlink() or path_spelling(requested.absolute()) != resolved_path(requested):
        raise NativeBridgeError("native_bridge.project_path_invalid")
    try:
        project = session_project(workspace.resolve(), host)
    except NativeBridgeError as error:
        if str(error) != "native_bridge.project_declaration_missing":
            raise
        if not declares_product(requested.resolve(), host):
            raise
        project = requested.resolve()
    if resolved_path(requested) != resolved_path(project):
        raise NativeBridgeError("native_bridge.project_mismatch")
    declaration = project / native_configuration(host)
    if any(path.is_symlink() for path in (project, declaration.parent, declaration)):
        raise NativeBridgeError("native_bridge.configuration_path_invalid")
    return project.resolve()


def files_unavailable(
    error: OSError, *, project: Path, workspace: Path | None = None
) -> dict[str, Any]:
    """Name only an admitted local path and its category, never the exception's prose.

    Args:
        error: The failed local file operation, used only for its class and filename.
        project: The admitted absolute project root bounding safe path disclosure.
        workspace: The served workspace, when separately available.

    Returns:
        A refusal with the failure category, admitted path when known and remedy.
    """
    candidate = Path(error.filename) if isinstance(error.filename, str) else None
    safe_path: Path | None = None
    category = "PROJECT_FILES"
    if candidate is not None:
        candidate = candidate.absolute()
        if candidate.is_relative_to(project):
            safe_path = candidate
            category = (
                "PROJECT_BINDING"
                if candidate == project / PROJECT_BINDING_FOLDER / BINDING_NAME
                else "HOST_DECLARATIONS"
                if candidate.is_relative_to(project / PROJECT_BINDING_FOLDER)
                or candidate.is_relative_to(project / Path(claude_profile().configuration).parent)
                else "PROJECT_FILES"
            )
        elif workspace is not None and candidate.is_relative_to(workspace):
            safe_path, category = candidate, "WORKSPACE"
    code = f"native_bridge.files_unavailable:{type(error).__name__}"
    return {
        "status": "REFUSED",
        "failure_code": code,
        "reason": code,
        "path_category": category,
        **({"path": str(safe_path)} if safe_path is not None else {}),
        **refusal_words(code),
    }


def _declarations(profile: HostProfile) -> Path:
    own_cards = profile.role_tools is not None  # no release holds them
    if not INSTALLED or own_cards or (ROOT / profile.configuration).is_file():
        return ROOT
    others = (ROOT / native_configuration(host) for host in HOSTS if host != profile.host_id)
    return ROOT if any(path.is_file() for path in others) else RESOURCE_ROOT


def _project_role_tools(
    prefix: tuple[str, ...],
    launches: tuple[tuple[str, ...], ...],
    roles: dict[str, bytes],
    rules: HostSetupRules,
    quoting: str = "posix",
) -> dict[tuple[str, ...], dict[str, bytes]]:
    """Apply the verified role rules to the admitted templates and launches."""
    installed = join(list(prefix), quoting)
    launchers = {launch: bundle_command(launch) for launch in launches}
    changed = tuple(dict.fromkeys(value for value in launchers.values() if value != installed))
    projected: dict[str, dict[str, bytes]] = {installed: roles}
    if roles and changed:
        templates = {name: data.decode("utf-8") for name, data in roles.items()}
        for launcher in changed:
            version = rules.render_role_tools(templates, installed, launcher)
            projected[launcher] = {name: data.encode("utf-8") for name, data in version.items()}
    return {launch: projected.get(value, roles) for launch, value in launchers.items()}


def _installed_command_renderer(
    prefix: tuple[str, ...], profile: HostProfile
) -> Callable[[bytes, str], bytes]:
    """Compile this project's installed command projection once."""
    portable = command_prefix(portable=True)
    if prefix == portable:
        return lambda data, _relative: data
    pattern = runtime_resources.native_command_pattern(RESOURCE_ROOT, portable[0])
    prefixes = {kind: join(list(prefix), kind) for kind in ("powershell", "posix")}
    marker = "alphalattice-command-prefix"
    binding = runtime_json("config/registries/messages.json")["entries"]["setup.tool.prefixes"][
        "words"
    ]["en"]
    block = f"<!-- {marker} -->\n{binding.format(**prefixes)}\n<!-- /{marker} -->\n\n"
    kept_block = re.compile(rf"(?s)<!-- {marker} -->.*?<!-- /{marker} -->\n\n")
    key = profile.toml.instruction_key if profile.toml is not None else None

    def render(data: bytes, relative: str) -> bytes:
        suffix = runtime_resources.native_guidance_format(relative)
        if suffix is None:
            return data
        text = data.decode("utf-8")
        if suffix == ".md" and (relative == "AGENTS.md" or relative.startswith(".agents/")):
            text = kept_block.sub("", text, count=1)
            if not pattern.search(text):
                return data
            start = text.find("\n---\n", 4) + 5 if text.startswith("---\n") else 0
            return (text[:start] + block + text[start:]).encode("utf-8")
        if suffix == ".toml":
            if key is None:
                return data
            return runtime_resources.bind_native_toml_commands(
                text, key, pattern, prefixes[profile.shell]
            ).encode("utf-8")
        lines, quoting = [], profile.shell
        for line in text.splitlines(keepends=True):
            if line.startswith("```"):
                quoting = {
                    "powershell": "powershell",
                    "ps1": "powershell",
                    "bash": "posix",
                    "sh": "posix",
                }.get(line.strip()[3:], profile.shell)
            lines.append(pattern.sub(prefixes[quoting].replace("\\", "\\\\"), line))
        return "".join(lines).encode("utf-8")

    return render


class Kept(TypedDict, total=False):
    """What setup left as the person changed it."""

    file: str
    new: str
    """Where this release's text of the file stands, for the person to take from."""
    entry: str
    """The part of the file that was left, where the rest was written."""
    starts: str
    """The release a server entry that was left starts, where it names one."""


SHIPPED_FOLDER: Final = ".alphalattice/shipped"
"""Where a project keeps this release's text of a file the person changed. No app reads it."""


def _project_file(relative: str) -> tuple[Path, bytes | None]:
    """A file of the project by its path there, never through a link out of it, as it stands."""
    path = ROOT / relative
    if path.is_symlink() or not resolved_path(path).is_relative_to(path_spelling(ROOT)):
        raise NativeBridgeError("native_bridge.configuration_path_invalid")
    return path, path.read_bytes() if path.exists() else None


def _own_release(relative: str, stands: bytes, ours: Iterable[bytes]) -> str | None:
    """The release a file of the project still reads as, on whatever computer it was written:
    empty for this one, the first that shipped it for an earlier one, None for the person's."""
    same = released_texts.plain(relative, stands)
    if any(same == released_texts.plain(relative, one) for one in ours):
        return ""
    return released_texts.release_of(relative, stands)


def _guidance_document(
    relative: str,
    profile: HostProfile,
    original: bytes | None,
    data: bytes,
    role: bool,
    kept: list[Kept],
    *,
    own: bool = False,
    first: bool = True,
) -> tuple[Path, bytes, bytes | None]:
    """Plan one guidance write. A text that is our `own` is renewed. One the person changed stays
    and goes to `kept`, with this release's beside it; the `first` setup of a project refuses it
    instead, for none of ours stands there yet. A file setup makes has no `original`."""
    path, previous = _project_file(relative)
    shipped = original is not None and ROOT == RESOURCE_ROOT
    if shipped:
        previous = original
    if relative == profile.configuration and previous is not None:
        data = _merge_installed_declaration(data, previous, profile, kept, first=first)
    elif previous is not None and previous != data and not shipped and not own:
        if first:
            raise _ConfigurationDiffers("roles" if role else "guidance", relative)
        kept.append({"file": relative, "new": f"{SHIPPED_FOLDER}/{relative}"})
        path, previous = _project_file(f"{SHIPPED_FOLDER}/{relative}")
    return path, data, previous


def _own_cards(profile: HostProfile, *prefixes: tuple[str, ...]) -> list[dict[str, bytes]]:
    """The members' cards of an app that declares a form of its own, by their place in a project:
    the shipped cards read once, and made with the commands of each installation in `prefixes`.
    One read as permissions is kept to the commands Claude Code's card is kept to, a bundle's by
    the launch its README prints.

    No release holds them: they are made from the shipped cards as a folder is set up, so an app
    stays the one file that declares it.
    """
    if profile.role_tools is None:
        return [{} for _ in prefixes]
    from alphalattice.protocols.plugin_contract.agent_host import CARD_FOLDER  # lazy: setup alone

    shipped = {
        f"{profile.roles}/{path.name}": path.read_text("utf-8").encode()
        for path in sorted((RESOURCE_ROOT / CARD_FOLDER).iterdir())
        if path.name.startswith("alphalattice_")
    }

    def made(prefix: tuple[str, ...]) -> dict[str, bytes]:
        ordinary = _installed_command_renderer(prefix, profile)
        cards = {name: ordinary(card, name) for name, card in shipped.items()}
        if profile.role_form == "permissions":
            launch, rules = bundle_tool_command(), claude_profile().markdown_setup
            cards = _project_role_tools(prefix, (launch,), cards, rules, profile.shell)[launch]
        return {name: profile.member_card(card.decode()).encode() for name, card in cards.items()}

    return [made(prefix) for prefix in prefixes]


def _server_launch() -> list[str]:
    """Start the MCP server through the same installed tool that runs configure."""
    beside = Path(sys.executable).with_name("alphalattice" + (".exe" if os.name == "nt" else ""))
    *launch, script = project_layout.own_launch() or (str(beside),)
    named = Path(script).with_stem(f"{Path(script).stem}-mcp")
    return [*launch, str(named)]


def _own_server(
    profile: HostProfile, kept: list[Kept], *, first: bool = True
) -> dict[Path, tuple[bytes, bytes | None]]:
    """The app's settings file with our server in it, where its declaration says how it lists one:
    started as this installation's own command is, by the launch that found it. An entry that
    another installation of ours wrote is renewed; one the person changed is refused at the
    `first` setup of a project, and stays and goes to `kept` at a later one."""
    if profile.server is None:
        return {}
    path = ROOT / profile.configuration
    if path.is_symlink() or not resolved_path(path).is_relative_to(resolved_path(ROOT)):
        raise NativeBridgeError("native_bridge.configuration_path_invalid")
    previous = path.read_bytes() if path.exists() else None
    try:
        settings = {} if previous is None else json.loads(previous)
        joined, another = profile.with_our_server(settings, _server_launch())
    except (TypeError, ValueError):
        raise _ConfigurationDiffers("configuration", profile.configuration) from None
    if another is not None:
        listed = joined
        for name in profile.server.place:
            listed = listed[name]
        ours = {**profile.server.entry, "command": _server_launch()}
        if released_texts.only_started_otherwise(listed[_SERVER_ID], ours):
            listed[_SERVER_ID] = ours
        elif first:
            raise _ConfigurationDiffers("server", profile.configuration, server=another)
        else:
            kept.append(_kept_entry(profile.configuration, another, listed[_SERVER_ID]))
    if previous is not None and joined == settings:
        return {}
    if previous is None:
        text = json.dumps(joined, indent=2, ensure_ascii=False) + "\n"
    else:
        try:
            text = _extend_jsonc(previous.decode("utf-8-sig"), settings, joined)
            if previous.startswith(b"\xef\xbb\xbf"):
                text = "\ufeff" + text
        except (TypeError, ValueError):
            raise _ConfigurationDiffers("configuration", profile.configuration) from None
    return {path: (text.encode("utf-8"), previous)}


def _overlay_place(profile: HostProfile) -> str | None:
    return profile.first_request.overlay if profile.patch == "cordis" else None


def _project_mcp_overlay(
    profile: HostProfile, kept: list[Kept], *, first: bool = True
) -> dict[Path, tuple[bytes, bytes | None]]:
    """Write the project patch understood by DeepSeek Harness, by the rule of `_own_server`."""
    if (relative := _overlay_place(profile)) is None:
        return {}
    command, *args = _server_launch()
    config: dict[str, object] = {
        "transport": "stdio",
        "serverName": _SERVER_ID,
        "command": command,
        "args": args,
        "startupTimeoutMs": 30000,
    }
    entry = {"id": "mcp-alphalattice", "name": "@deepseek-ai/dsh-mcp-client", "config": config}
    patch = [{"insert": [entry]}]
    data = (json.dumps(patch, indent=2, ensure_ascii=False) + "\n").encode()
    own, starts = False, None
    if (stands := _project_file(relative)[1]) is not None:
        with suppress(ValueError, LookupError, TypeError):
            held = json.loads(stands)
            starts = released_texts.starts(held)
            row = held[0]["insert"][0]
            if released_texts.only_started_otherwise(row["config"], config):
                row["config"] = config
                own = held == patch
    path, written, before = _guidance_document(
        relative, profile, None, data, False, kept, own=own, first=first
    )
    if starts is not None and kept and kept[-1]["file"] == relative:
        kept[-1]["starts"] = starts
    return {path: (written, before)}


def _kept_entry(file: str, entry: str, stands: object) -> Kept:
    kept: Kept = {"file": file, "entry": entry}
    if entry.endswith(f".{_SERVER_ID}") and (release := released_texts.starts(stands)) is not None:
        kept["starts"] = release
    return kept


def _guidance_still_admitted(path: Path, previous: bytes) -> None:
    try:
        if path.read_bytes() == previous:
            return
    except FileNotFoundError:
        pass
    raise _ConfigurationDiffers("guidance", path.relative_to(ROOT).as_posix())


def _write_guidance(documents: dict[Path, tuple[bytes, bytes | None]]) -> None:
    """Write what was planned, once every file of it was admitted."""
    for path, (data, previous) in documents.items():
        if data == previous:
            continue
        check = partial(_guidance_still_admitted, path, previous) if previous is not None else None
        client.publish_whole(path, data, replace=check is not None, before_replace=check)


class ShippedGuidance(NamedTuple):
    """The guidance this release has for one app's project, each file by its path there."""

    originals: dict[str, bytes]
    made: dict[str, bytes]
    """The cards of an app that has a form of its own, made from the shipped ones."""
    written: dict[str, bytes]
    """What setup writes, the commands as this installation runs them."""
    roles: frozenset[str]
    otherwise: dict[str, bytes]
    """The same where our command is found the other way: by its path, or by its name."""

    def forms(self, name: str) -> tuple[bytes, ...]:
        """This release's own text of a file, as it ships and in each way that setup writes it."""
        held = (self.originals, self.made, self.written, self.otherwise)
        return tuple(texts[name] for texts in held if name in texts)


def shipped_guidance(
    host: str, generated: GeneratedApp | None = None, *, generic: bool = False
) -> ShippedGuidance:
    """Render this release's guidance for `host` as setup writes it into any project.

    General guidance keeps the installed tool command. The bundle permissions use the
    same launch as the README and leave workspace, data root and key to the command.
    """
    prefix, named = tool_command(), command_prefix(portable=True)
    profile = native_profile(host)
    declaration = profile.configuration
    host_directory = Path(declaration).parent.as_posix()
    role_directory = profile.roles
    inputs = ["AGENTS.md"]
    if not generic:
        manifest = runtime_resources.json_file(RESOURCE_ROOT / runtime_resources.RUNTIME_MANIFEST)
        inputs.append(profile.guide)
        for directory in manifest["directories"]:
            if directory.startswith((host_directory + "/", ".agents/", role_directory)):
                inputs.extend(
                    path.relative_to(RESOURCE_ROOT).as_posix()
                    for path in (RESOURCE_ROOT / directory).rglob("*")
                    if path.is_file()
                )
        if profile.keeps_settings:
            inputs.append(declaration)
    originals = {name: (RESOURCE_ROOT / name).read_bytes() for name in sorted(set(inputs))}
    server_files = set(generated["servers"]) if generated else set()
    generated_files = {
        name: text.encode("utf-8")
        for name, text in (generated["files"] if generated else {}).items()
        if name not in server_files
    }
    # Keep the canonical guide and the compatibility bootstrap already in the project.
    generated_files.pop("AGENTS.md", None)
    if generic or any(name.startswith(role_directory + "/") for name in generated_files):
        made, own = {}, {}
    else:
        made, own = _own_cards(profile, named, prefix)
    originals.update(generated_files)

    def written(prefix: tuple[str, ...], own: dict[str, bytes]) -> dict[str, bytes]:
        ordinary = _installed_command_renderer(prefix, profile)
        rendered = {name: ordinary(data, name) for name, data in originals.items()} | own
        if INSTALLED:
            canonical = runtime_resources.SCRIPT_LIBRARIES_RESOURCE
            destination = ".agents/script-libraries.json"
            rendered[destination] = runtime_resources.resource_path(
                RESOURCE_ROOT, canonical
            ).read_bytes()
        if (rules := profile.setup) is not None:
            launch = bundle_tool_command()
            cards = {name: data for name, data in rendered.items() if name.startswith(roles)}
            rendered |= _project_role_tools(prefix, (launch,), cards, rules)[launch]
        return rendered

    roles = role_directory + "/"
    texts = written(prefix, own)
    other = released_texts.own_places()[:1] if prefix == named else named
    otherwise = written(other, _own_cards(profile, other)[0] if made else {})
    cards = frozenset(name for name in texts if name.startswith(roles))
    return ShippedGuidance(originals, made, texts, cards, otherwise)


class Renewal(NamedTuple):
    """What setup did to the texts that stood in the project."""

    release: str | None
    """The release they were from, where they were an earlier one's."""
    renewed: int
    removed: tuple[str, ...]
    kept: tuple[Kept, ...]


def _retired_cards(
    profile: HostProfile, written: Mapping[str, bytes], kept: list[Kept]
) -> dict[Path, bytes]:
    """The role cards an earlier release wrote under names this one no longer uses, each as it
    stands; one the person changed goes to `kept`. A name that another app of this project still
    uses is no retired one."""
    folder = f"{profile.roles}/"
    gone = [name for name in released_texts.released() if name.startswith(folder)]
    stands = {name: _project_file(name) for name in gone if name not in written and "#" not in name}
    stands = {name: found for name, found in stands.items() if found[1] is not None}
    if not stands:
        return {}
    templates = generated_apps(RESOURCE_ROOT)
    for other, app in AGENT_HOSTS.items():
        with suppress(ValueError):
            if other != profile.host_id and project_declared(ROOT, app.configuration, other):
                for name in shipped_guidance(other, templates.get(other)).written:
                    stands.pop(name, None)
    retired: dict[Path, bytes] = {}
    for name, (path, body) in stands.items():
        assert body is not None
        if released_texts.release_of(name, body) is not None:
            retired[path] = body
            continue
        stem = name.partition(".md")[0]
        now = next((one for one in written if one.startswith(f"{stem}.")), None)
        kept.append({"file": name, **({"new": now} if now else {})})
    return retired


def _install_declarations(
    host: str,
    generated: GeneratedApp | None = None,
    *,
    generic: bool = False,
    servers: dict[Path, tuple[bytes, bytes | None]] | None = None,
) -> Renewal:
    """Project shipped guidance and match each bundle action to its installed launch."""
    profile = native_profile(host)
    kept: list[Kept] = []
    if not INSTALLED and (ROOT != RESOURCE_ROOT or tool_command() == command_prefix(portable=True)):
        (made,) = _own_cards(profile, command_prefix(portable=True))
        cards = {}
        for name, card in made.items():
            stands = _project_file(name)[1]
            own = stands is not None and _own_release(name, stands, (card,)) is not None
            path, data, before = _guidance_document(name, profile, None, card, True, kept, own=own)
            cards[path] = data, before
        server = _own_server(profile, kept) | _project_mcp_overlay(profile, kept)
        _write_guidance(cards | server | (servers or {}))
        return Renewal(None, 0, (), ())
    shipped = shipped_guidance(host, generated, generic=generic)
    found = {
        name: _own_release(name, stands, shipped.forms(name))
        for name in shipped.written
        if name != profile.configuration and (stands := _project_file(name)[1]) is not None
    }
    first = all(release is None for release in found.values())
    documents: dict[Path, tuple[bytes, bytes | None]] = {}
    renewed = 0
    for name, text in shipped.written.items():
        path, data, before = _guidance_document(
            name,
            profile,
            shipped.originals.get(name),
            text,
            name in shipped.roles,
            kept,
            own=found.get(name) is not None,
            first=first,
        )
        documents[path] = data, before
        renewed += bool(found.get(name))
    retired = {} if first or not shipped.roles else _retired_cards(profile, shipped.written, kept)
    server = _own_server(profile, kept, first=first)
    server |= _project_mcp_overlay(profile, kept, first=first)
    _write_guidance(documents | server | (servers or {}))
    for path, stands in retired.items():
        _guidance_still_admitted(path, stands)
        unlink_with_retry(path)
    older = [release for release in found.values() if release]
    return Renewal(
        released_texts.newest(older) if older else None,
        renewed,
        tuple(path.relative_to(ROOT).as_posix() for path in retired),
        tuple(kept),
    )


class Older(NamedTuple):
    """What an earlier release still does in a project."""

    release: str
    server: str | None = None
    """The settings file whose entry for our server starts that release, where that alone is
    older: setup leaves an entry that was changed, so this line is the person's to change."""


def program_version() -> str:
    """The release of the program that runs."""
    return dict(package_versions(("alphalattice",)))["alphalattice"]


def older_texts(project: Path, host: str) -> Older | None:
    """What of an earlier release a project still has: the latest whose guide, skill, card or
    server entry stands there as it wrote them, which setup renews; else the one that the entry
    for our server names, whoever wrote that entry. None where all is this release's or the
    person's own."""
    if not INSTALLED:
        return None
    generated = generated_apps(RESOURCE_ROOT).get(host)
    shipped = shipped_guidance(host, generated)
    profile = native_profile(host)
    settings = profile.configuration
    found: list[str] = []
    for name in shipped.written:
        path = project / name
        if path.is_symlink() or not path.is_file():
            continue
        stands = path.read_bytes()
        if name != settings:
            if stands != shipped.written[name]:
                found.append(_own_release(name, stands, shipped.forms(name)) or "")
            continue
        table = f"mcp_servers.{_SERVER_ID}"
        entry = released_texts.entry_of(stands.decode("utf-8", "replace"), table)
        now = released_texts.entry_of(shipped.written[name].decode("utf-8"), table)
        if entry is not None and now is not None and entry.splitlines() != now.splitlines():
            found.append(released_texts.entry_release(settings, table, entry) or "")
    if releases := [release for release in found if release]:
        return Older(released_texts.newest(releases))
    listed = generated["servers"] if generated else ()
    for name in filter(None, dict.fromkeys((settings, _overlay_place(profile), *listed))):
        starts, now = _server_starts(project / name), program_version()
        if starts and released_texts.number(starts) < released_texts.number(now):
            return Older(starts, name)
    return None


def _server_starts(path: Path) -> str | None:
    """The release that the entry for our server in an app's settings names, if it names one."""
    if path.is_symlink() or not path.is_file():
        return None
    text = path.read_text("utf-8-sig", errors="replace")
    settings: object = None
    with suppress(ValueError):
        if path.suffix == ".toml":
            settings = tomllib.loads(text)
        elif path.suffix in {".yaml", ".yml"}:
            yaml = importlib.import_module("yaml")  # lazy: only a YAML declaration needs it
            settings = _read_server_yaml(text, yaml)
        else:
            settings = json.loads(_jsonc_text(text)[1])

    def entries(held: object, name: object = None) -> Iterator[object]:
        if isinstance(held, dict):
            if _SERVER_ID in {name, held.get("name"), held.get("serverName")}:
                yield {key: held.get(key) for key in ("command", "args")}
            for key, inner in held.items():
                yield from entries(inner, key)
        elif isinstance(held, list):
            for inner in held:
                yield from entries(inner)

    named = (released_texts.starts(entry) for entry in entries(settings))
    return next((release for release in named if release is not None), None)


def older_texts_said(project: Path, host: str) -> dict[str, Any] | None:
    """What an answer says of a project where an earlier release still serves, and how that ends;
    None where there is nothing to say."""
    if (older := older_texts(project, host)) is None:
        return None
    now = program_version()
    if older.server is not None:
        slots = {"file": older.server, "release": older.release, "now": now}
        detail = worded("native_setup.server_kept", slots=slots)
        return {"starts": older.release, "program": now, "file": older.server, "detail": detail}
    return {
        "texts_from": older.release,
        "program": now,
        "detail": worded("native_setup.older_texts", slots={"release": older.release, "now": now}),
        "next_commands": {"renew": declaration_setup(project, host)[0]},
    }


_PORTABLE_SERVER = "alphalattice-mcp"
_SERVER_ID = "alphalattice"
_JSON_STRING = r'"(?:\\.|[^"\\])*"'
_JSONC_COMMENTS = re.compile(f"({_JSON_STRING})|//[^\\r\\n]*|/\\*[\\s\\S]*?\\*/")
_JSONC_TRAILING = re.compile(f"({_JSON_STRING})|,(?=\\s*[}}\\]])")


def _jsonc_text(source: str) -> tuple[str, str]:
    """Mask comments and trailing commas while retaining the source offsets."""
    masked = _JSONC_COMMENTS.sub(
        lambda m: m[1] or re.sub(r"[^\r\n]", " ", m[0]),
        source,
    )
    return masked, _JSONC_TRAILING.sub(lambda m: m[1] or " ", masked)


def _bind_server_values(value: Any, launch: list[str]) -> Any:
    """Bind the generated map, argv or shell-string server to this installation."""
    if isinstance(value, list):
        return [_bind_server_values(item, launch) for item in value]
    if not isinstance(value, dict):
        return value
    command = value.get("command")
    if command == _PORTABLE_SERVER:
        args = [*launch[1:], *value.get("args", ())]
        return {**value, "command": launch[0], **({"args": args} if args else {})}
    if command == [_PORTABLE_SERVER]:
        return {**value, "command": launch}
    return {
        key: shlex.join(launch)
        if key == _SERVER_ID and item == _PORTABLE_SERVER
        else _bind_server_values(item, launch)
        for key, item in value.items()
    }


def _merge_server_values(existing: Any, generated: Any) -> Any:
    """Add our entry without changing either a different server or personal settings."""
    if isinstance(existing, dict) and isinstance(generated, dict):
        merged = dict(existing)
        for key, value in generated.items():
            if key not in existing:
                merged[key] = value
            elif key == _SERVER_ID:
                if json.dumps(existing[key], sort_keys=True) != json.dumps(value, sort_keys=True):
                    if not released_texts.only_started_otherwise(existing[key], value):
                        raise ValueError("native_bridge.existing_configuration_differs")
                    merged[key] = value
            else:
                merged[key] = _merge_server_values(existing[key], value)
        return merged
    if (
        isinstance(existing, list)
        and isinstance(generated, list)
        and all(isinstance(row, dict) and isinstance(row.get("name"), str) for row in generated)
    ):
        after = {row["name"]: row for row in generated}
        names = tuple(after)
        ours = [row for row in existing if isinstance(row, dict) and row.get("name") in names]
        before = {row["name"]: row for row in ours}
        if len(before) == len(ours) and len(after) == len(generated):
            if _merge_server_values(before, after) != {**after, **before}:
                raise ValueError("native_bridge.existing_configuration_differs")
            return [*existing, *(after[name] for name in after if name not in before)]
    if existing == generated and type(existing) is type(generated):
        return existing
    raise ValueError("native_bridge.existing_configuration_differs")


def _extend_jsonc(source: str, existing: Any, merged: Any) -> str:
    """Insert the added entries at their original object or array, and our own server's entry in
    its place, without rewriting the rest."""
    masked, clean = _jsonc_text(source)
    decode = json.JSONDecoder().raw_decode
    edits: list[tuple[int, int, str]] = []
    newline = "\r\n" if "\r\n" in source else "\n"

    def nonblank(start: int) -> int:
        return len(clean) - len(clean[start:].lstrip())

    def additions(start: int, previous: Any, expected: Any) -> None:
        _, end = decode(clean, start)
        if isinstance(previous, dict):
            added = {name: value for name, value in expected.items() if name not in previous}
            index = nonblank(start + 1)
            while clean[index] != "}":
                key, after = decode(clean, index)
                value_start = nonblank(nonblank(after) + 1)
                _, stop = decode(clean, value_start)
                if previous[key] != expected[key] and key == _SERVER_ID:
                    line = clean[clean.rfind("\n", 0, index) + 1 : index]
                    indent = line[: len(line) - len(line.lstrip())]
                    entry = json.dumps(expected[key], ensure_ascii=False, indent=2)
                    edits.append((value_start, stop, entry.replace("\n", newline + indent)))
                elif previous[key] != expected[key]:
                    additions(value_start, previous[key], expected[key])
                index = nonblank(stop)
                if clean[index] == ",":
                    index = nonblank(index + 1)
        else:
            added = expected[len(previous) :]
        if added:
            closing = end - 1
            comma = "," if previous and not masked[:closing].rstrip().endswith(",") else ""
            new_values = json.dumps(added, ensure_ascii=False, indent=2)[1:-1].strip("\n")
            added_text = f"{comma}{newline}{new_values.replace(chr(10), newline)}{newline}"
            edits.append((closing, closing, added_text))

    additions(nonblank(0), existing, merged)
    for start, stop, text in sorted(edits, reverse=True):
        source = source[:start] + text + source[stop:]
    if json.loads(_jsonc_text(source)[1]) != merged:
        raise ValueError("native_bridge.existing_configuration_differs")
    return source


def _bound_toml_template(text: str, launch: list[str], *, app: str) -> str:
    """Replace the one portable command in Rulesync's TOML declaration."""
    expression = re.compile(r'(?m)^command = ("alphalattice-mcp"|\[ *"alphalattice-mcp" *\])$')

    def replace(match: re.Match[str]) -> str:
        if app == "vibe" or match[1].startswith("["):
            return "command = " + json.dumps(launch, ensure_ascii=False)
        args = "\nargs = " + json.dumps(launch[1:], ensure_ascii=False) if len(launch) > 1 else ""
        return "command = " + json.dumps(launch[0], ensure_ascii=False) + args

    bound, count = expression.subn(replace, text)
    if count != 1:
        raise ValueError("native_bridge.configuration_path_invalid")
    return bound


class _ServerFileRefused(_ConfigurationDiffers):
    """A native settings file we cannot extend without changing its prior contents."""

    def __init__(self, app: str, path: str, reason: str, addition: str) -> None:
        super().__init__("server", path)
        self.app, self.reason, self.addition = app, reason, addition

    def answer(self) -> dict[str, str]:
        return {
            "configuration_field": self.field,
            "configuration_file": self.file or "",
            "app": self.app,
            "detail": f"{self.app} settings at {self.file}: {self.reason}.",
            "manual_configuration": self.addition,
            "next_action": "ADD_THE_SERVER_IN_THE_APP_CONFIGURATION",
        }


def _vibe_product_alias(servers: object) -> str | None:
    """Find a distinct spelling Vibe's MCP name validator reads as the product name."""
    if not isinstance(servers, list):
        return None
    for server in servers:
        name = server.get("name") if isinstance(server, dict) else None
        # Vibe v2.20.0, vibe/core/config/models.py: _MCPBase.normalize_name.
        if (
            isinstance(name, str)
            and name != _SERVER_ID
            and re.sub(r"[^a-zA-Z0-9_-]", "_", name).strip("_-")[:256] == _SERVER_ID
        ):
            return name
    return None


def _insert_vibe_server(
    source: str, template: str, existing: dict[str, Any], expected: dict[str, Any]
) -> tuple[str, dict[str, Any]]:
    """Put a new entry inside an already declared TOML array value."""
    key = "mcp_servers"
    array = re.search(
        r"""(?m)^[ \t]*(?:mcp_servers|"mcp_servers"|'mcp_servers')[ \t]*=[ \t]*\[""", source
    )
    if array is None or set(tomllib.loads(template)) != {key} or key not in existing:
        return source + "\n" + template, expected

    previous = existing[key]
    added = expected[key][len(previous) :]
    body = template.strip().splitlines()
    if body[0] != "[[mcp_servers]]" or len(added) != 1:
        raise ValueError("the TOML array could not be extended in its existing form")
    inline = "{ " + ", ".join(line for line in body[1:] if line) + " }"
    changed = source[: array.end()] + inline + (", " if previous else "") + source[array.end() :]
    return changed, {**expected, key: [*added, *previous]}


def _read_server_yaml(source: str, yaml: Any) -> Any:
    try:
        return yaml.safe_load(source)
    except yaml.YAMLError as error:
        raise ValueError("invalid YAML settings") from error


def _insert_yaml_server(source: str, bound: dict[str, Any], yaml: Any) -> str:
    """Insert only the generated YAML subtree using the existing mapping's source marks."""
    node = yaml.compose(source, Loader=yaml.SafeLoader)
    if node is None:
        return source + "\n" + str(yaml.safe_dump(bound, allow_unicode=True, sort_keys=False))

    def insert(mapping: Any, added: dict[str, Any]) -> str:
        if not isinstance(mapping, yaml.MappingNode):
            raise ValueError("the YAML server section must be a mapping")
        if mapping.flow_style:
            position = mapping.start_mark.index + 1
            new_entries = json.dumps(added, ensure_ascii=False)[1:-1]
            text = new_entries + (", " if mapping.value else "")
        else:
            key = mapping.value[0][0]
            position, column = key.start_mark.index, key.start_mark.column
            indent = " " * column
            newline = "\r\n" if "\r\n" in source else "\n"
            text = yaml.safe_dump(added, allow_unicode=True, sort_keys=False)
            text = text.replace("\n", newline + indent)
        return source[:position] + text + source[position:]

    if not isinstance(node, yaml.MappingNode):
        raise ValueError("the YAML settings must be a mapping")
    (section,) = bound
    section_nodes = [value for key, value in node.value if key.value == section]
    if not section_nodes:
        return insert(node, bound)
    (mapping,) = section_nodes
    return insert(mapping, bound[section])


def _generated_server(
    name: str, text: str, launch: list[str], *, app: str
) -> tuple[Path, bytes, bytes | None]:
    path = ROOT / name
    if path.is_symlink() or not resolved_path(path).is_relative_to(resolved_path(ROOT)):
        raise NativeBridgeError("native_bridge.configuration_path_invalid")
    is_yaml = path.suffix in {".yaml", ".yml"}
    read: Callable[[str], Any]
    if path.suffix == ".toml":
        example = _bound_toml_template(text, launch, app=app)
        read = tomllib.loads
        bound = read(example)
    elif is_yaml:
        yaml = importlib.import_module("yaml")  # lazy: only a YAML declaration needs it
        read = partial(_read_server_yaml, yaml=yaml)
        bound = _bind_server_values(read(text), launch)
        example = yaml.safe_dump(bound, allow_unicode=True, sort_keys=False)
    else:
        read = lambda source: json.loads(_jsonc_text(source)[1])
        bound = _bind_server_values(read(text), launch)
        example = json.dumps(bound, indent=2, ensure_ascii=False) + "\n"
    try:
        previous = path.read_bytes()
    except FileNotFoundError:
        return path, example.encode("utf-8"), None
    except OSError:
        raise _ServerFileRefused(
            app, name, "the existing settings could not be read", example
        ) from None

    reason = "the file cannot be read in the app's configuration format"
    try:
        personal = previous.decode("utf-8-sig")
        existing = read(personal)
        if existing is None and is_yaml and yaml.compose(personal) is None:
            existing = {}
        reason = "the existing settings cannot accept this server"
        if not isinstance(existing, dict):
            raise ValueError("the settings file must contain a mapping")
        reason = "the product server name or its settings conflict with this installation"
        if app == "vibe" and (alias := _vibe_product_alias(existing.get("mcp_servers"))):
            reason = f"the existing server {alias!r} has the product name in Vibe"
            raise ValueError("native_bridge.existing_configuration_differs")
        expected = _merge_server_values(existing, bound)
        if expected == existing:
            return path, previous, previous
        reason = "the server cannot be inserted while preserving every existing byte"
        if path.suffix == ".toml":
            changed, expected = _insert_vibe_server(personal, example, existing, expected)
        elif is_yaml:
            changed = _insert_yaml_server(personal, bound, yaml)
        else:
            changed = _extend_jsonc(personal, existing, expected)
        parsed = read(changed)
        if parsed != expected:
            raise ValueError("the app parser read a different configuration")
    except (TypeError, ValueError, UnicodeError, OSError):
        raise _ServerFileRefused(app, name, reason, example) from None
    result = changed.encode("utf-8")
    if previous.startswith(b"\xef\xbb\xbf"):
        result = b"\xef\xbb\xbf" + result
    return path, result, previous


def _merge_installed_declaration(
    source: bytes, existing: bytes, profile: HostProfile, kept: list[Kept], *, first: bool
) -> bytes:
    """Admit product roles, MCP and the file's own settings without replacing any the person set.
    A table that still reads as an earlier release wrote it is renewed in its place. One the
    person changed stays and goes to `kept`, but the `first` setup of a project refuses a role's.
    """
    if profile.toml is None:
        if not isinstance(json.loads(existing), dict):
            raise NativeBridgeError("native_bridge.configuration_path_invalid")
        return existing
    rules = profile.toml_setup
    shipped, existing_text = source.decode(), existing.decode()
    expected = tomllib.loads(shipped)
    existing_config = tomllib.loads(existing_text)
    roles: list[str] = []
    servers: list[str] = []
    sections = (rules.roles_key, rules.servers_key)
    names = "|".join(map(re.escape, sections))
    for section in re.split(rf"(?=^\[(?:{names})\.)", shipped, flags=re.MULTILINE):
        if not section.startswith(tuple("[" + name + "." for name in sections)):
            continue
        family, name = section[1:].split("]", 1)[0].split(".", 1)
        declared = existing_config.get(family, {})
        if not isinstance(declared, dict):
            raise NativeBridgeError("native_bridge.configuration_path_invalid")
        if name in declared:
            if declared[name] == expected[family][name]:
                continue
            table = f"{family}.{name}"
            stands = released_texts.entry_of(existing_text, table)
            if (
                stands is not None
                and released_texts.entry_release(profile.configuration, table, stands)
                and tomllib.loads(stands)[family][name] == declared[name]
            ):
                ours = released_texts.entry_of(shipped, table) or ""
                ours = ours.replace("\n", "\r\n") if "\r\n" in stands else ours
                existing_text = existing_text.replace(stands, ours, 1)
            elif first and family == rules.roles_key:
                raise _ConfigurationDiffers("roles", profile.configuration, profile=name)
            else:
                kept.append(_kept_entry(profile.configuration, table, declared[name]))
            continue
        (roles if family == rules.roles_key else servers).append(section)
    updated = existing_text.encode()
    updated = updated + b"\n" + "".join(roles).encode() if roles else updated
    if servers:
        updated, without = updated + b"\n" + "".join(servers).encode(), updated
        try:
            tomllib.loads(updated.decode())
        except tomllib.TOMLDecodeError:
            # An inline TOML table cannot acquire a child table outside its own declaration.
            return without
    # Codex's own settings that serve the declared server, such as its start wait, stand before
    # the first table; one the person set stays.
    settings = [
        line + "\n"
        for line in shipped.partition("\n[")[0].splitlines()
        if line and not line.startswith("#") and line.split("=")[0].strip() not in existing_config
    ]
    return "".join(settings).encode() + updated


def strip_product_hooks(project: Path, host: str) -> int:
    """Remove the product's own retired lifecycle hook groups from a project it configures.

    An earlier configure could add ``SubagentStart`` and ``SubagentStop`` groups matching
    `PRODUCT_HOOK_MATCHER`; they called a command that no longer exists and kept the host's
    trust prompts. Only groups with exactly that matcher are removed; every other hook and
    setting stays as written.

    Args:
        project: The agent project being configured.
        host: ``claude-code`` or ``codex``.

    Returns:
        How many product hook groups were removed.

    Raises:
        NativeBridgeError: The declaration is a link or not the expected document.
    """
    if not native_profile(host).keeps_settings:
        return 0
    path = project / native_configuration(host)
    if path.is_symlink() or path.parent.is_symlink():
        raise NativeBridgeError("native_bridge.configuration_path_invalid")
    if not path.is_file():
        return 0
    removed = 0
    if (profile := native_profile(host)).setup is not None:
        rules = profile.markdown_setup
        document = json.loads(path.read_text(encoding="utf-8"))
        hooks = document.get(rules.hooks_key) if isinstance(document, dict) else None
        if not isinstance(hooks, dict):
            return 0
        for event in rules.retired_hook_events:
            groups = hooks.get(event)
            if not isinstance(groups, list):
                continue
            kept = [
                group
                for group in groups
                if not (
                    isinstance(group, dict)
                    and group.get(rules.hook_matcher_key) == rules.retired_hook_matcher
                )
            ]
            removed += len(groups) - len(kept)
            if kept:
                hooks[event] = kept
            else:
                hooks.pop(event, None)
        if removed:
            if not hooks:
                document.pop(rules.hooks_key, None)
            path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8", newline="\n")
        return removed
    rules = native_profile(host).toml_setup
    text = path.read_text(encoding="utf-8")
    lines = text.split("\n")
    kept_lines: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        table = next(
            (
                name
                for name in rules.retired_hook_events
                if line.strip() == f"[[{rules.hooks_key}.{name}]]"
            ),
            None,
        )
        following = lines[index + 1].strip() if index + 1 < len(lines) else ""
        if (
            table is not None
            and following == f"{rules.hook_matcher_key} = {json.dumps(rules.retired_hook_matcher)}"
        ):
            removed += 1
            index += 2
            # The group's own command tables belong to it until the next other table.
            while index < len(lines) and (
                not lines[index].strip().startswith("[")
                or lines[index].strip() == f"[[{rules.hooks_key}.{table}.{rules.hooks_key}]]"
            ):
                index += 1
            while kept_lines and not kept_lines[-1].strip():
                kept_lines.pop()
            if kept_lines and index < len(lines):
                kept_lines.append("")
            continue
        kept_lines.append(line)
        index += 1
    if removed:
        result = "\n".join(kept_lines).rstrip("\n") + "\n"
        tomllib.loads(result)
        path.write_text(result, encoding="utf-8", newline="\n")
    return removed


def _roles(host: str = TERMINAL_SETUP_APP, root: Path | None = None) -> list[str]:
    profile = native_profile(host)
    declarations = _declarations(profile) if root is None else root
    if profile.toml is None:
        return sorted(
            path.stem.removesuffix(".agent")
            for path in (declarations / profile.roles).glob("alphalattice_*" + profile.role_suffix)
        )
    with (declarations / profile.configuration).open("rb") as stream:
        agents = tomllib.load(stream).get(profile.toml_setup.roles_key, {})
    return sorted(name for name in agents if name.startswith("alphalattice_"))


def continue_here(project: Path, host: str) -> dict[str, Any]:
    """How the session that installed AlphaLattice continues the research.

    The installing session reads the guide and Skill by path. The disclosure explains how
    to pass the role to the host's subagent tool and check availability there.
    `open_session` gives Claude Code a fresh session in that project to load the role. An app
    whose file names no command for one reads on in the session it has.
    """
    folder = project.resolve()
    profile = native_profile(host)
    quoting = shell()
    directory = folder.as_posix() if quoting == "posix" else str(folder)
    if not profile.continuation:
        return {
            "read": [str(folder / "AGENTS.md"), str(folder / profile.skill)],
            "specialists": str(folder / profile.roles),
            "disclosure": str(
                worded("native_setup.read_on" if profile.start_member else "native_setup.one_agent")
            ),
        }
    if profile.setup is not None:
        launch = join(list(profile.continuation), quoting)
        if quoting == "powershell":
            enter = join(
                ["Set-Location", "-LiteralPath", directory, "-ErrorAction", "Stop"], quoting
            )
            command = f"{enter}; {launch}"
        else:
            enter = join(["cd", "--", directory], quoting)
            command = f"({enter} && {launch})"
    else:
        command = join(
            [directory if word == "{project}" else word for word in profile.continuation], quoting
        )
    return {
        "read": [str(folder / "AGENTS.md"), str(folder / profile.skill)],
        "specialists": str(folder / profile.roles),
        "open_session": command,
        **for_one_shell({"next_command": command}),
        "disclosure": str(worded("native_setup.specialist_route")).replace("{command}", command),
    }


def declare_project(project: Path, host: str) -> None:
    """Write exact host-local project metadata; it grants neither trust nor native authorship."""
    if host not in HOSTS:
        raise NativeBridgeError("native_bridge.configuration_path_invalid")
    _create_or_match(
        PROJECT_DECLARATION_NAME,
        {"schema": PROJECT_DECLARATION_SCHEMA, "host": host},
        project,
        directory=Path(native_configuration(host)).parent.as_posix(),
    )


def bind_session(
    project: Path,
    *,
    host: str,
    session_id: str,
    workspace: Path,
    usage: str = "read",
    roles: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Bind this exact host/Session without replacing another Session's workspace.

    The CLI and independent usage observer find this exact binding within the project.

    Args:
        project: The agent project, a checkout or a configured folder.
        host: The host running the session.
        session_id: The session, as its host names it.
        workspace: The workspace's folder.
        usage: ``off`` prevents native Session usage reads.
        roles: The admitted specialist roles; the project's own cards when omitted.

    Returns:
        The binding as written, with its project.

    Raises:
        NativeBridgeError: For a missing workspace, unsafe records, or a changed scope
            already bound to this exact host/Session.
    """
    if host not in HOSTS or usage not in {"read", "off"}:
        raise NativeBridgeError("native_bridge.binding_invalid")
    if (
        workspace.is_symlink()
        or (os.name == "nt" and workspace.is_junction())
        or path_spelling(workspace.absolute()) != resolved_path(workspace)
    ):
        raise NativeBridgeError("native_bridge.binding_path_invalid")
    if not workspace.is_dir():
        raise NativeBridgeError("native_bridge.workspace_missing")
    folder = str(workspace.resolve())
    document = {
        "session_id": session_id,
        "workspace": folder,
        "roles": list(roles) if roles is not None else _roles(host, project),
        "host": host,
        # Named only when off, so a binding written before the switch reads the same.
        **({"usage": "OFF"} if usage == "off" else {}),
    }
    selected = (host, session_id)
    existing = NativeResearchBinding.read(project, session=selected)
    if existing is None:
        document["observation_started_at"] = utc_now().isoformat()
    else:
        differences = (
            ("session", existing.session_id, session_id),
            ("workspace", existing.workspace.resolve(), workspace.resolve()),
            ("host", existing.host, host),
            ("roles", existing.roles, tuple(document["roles"])),
            ("usage", existing.usage, "OFF" if usage == "off" else "READ"),
        )
        for field, bound, requested in differences:
            if bound != requested:
                raise _ConfigurationDiffers(field)
        if existing.observation_started_at is not None:
            document["observation_started_at"] = existing.observation_started_at.isoformat()
    NativeResearchBinding.from_document(document)
    if existing is None:
        bindings, refusals = NativeResearchBinding.binding_entries(project)
        if len(bindings) + len(refusals) >= BINDING_RECORDS:
            raise NativeBridgeError("native_bridge.binding_limit_exceeded")
        legacy = project / PROJECT_BINDING_FOLDER / BINDING_NAME
        # The first binding retains the established compatibility path. A later
        # Session gets its own slot; nothing migrates, replaces or detaches the first.
        if not legacy.exists() and not legacy.is_symlink() and not bindings and not refusals:
            name, directory = BINDING_NAME, PROJECT_BINDING_FOLDER
        else:
            name = NativeResearchBinding.slot_path(project, selected).name
            directory = f"{PROJECT_BINDING_FOLDER}/{BINDING_DIRECTORY}"
        try:
            _create_or_match(name, document, project, directory=directory)
        except NativeBridgeError as error:
            # A concurrent bind of this exact Session may already have admitted the
            # same scope. Keep its checkpoint rather than generating a new one.
            if str(error) != "native_bridge.existing_configuration_differs":
                raise
            winner = NativeResearchBinding.read(project, session=selected)
            if winner is None and name == BINDING_NAME:
                # Two distinct Sessions can both see the project's first empty
                # record. The loser gets its own slot, preserving the winner's file.
                try:
                    _create_or_match(
                        NativeResearchBinding.slot_path(project, selected).name,
                        document,
                        project,
                        directory=f"{PROJECT_BINDING_FOLDER}/{BINDING_DIRECTORY}",
                    )
                except NativeBridgeError as slot_error:
                    if str(slot_error) != "native_bridge.existing_configuration_differs":
                        raise
                winner = NativeResearchBinding.read(project, session=selected)
            if winner is None:
                raise
            winner_differences = (
                ("workspace", winner.workspace.resolve(), workspace.resolve()),
                ("roles", winner.roles, tuple(document["roles"])),
                ("usage", winner.usage, "OFF" if usage == "off" else "READ"),
            )
            for field, bound, requested in winner_differences:
                if bound != requested:
                    raise _ConfigurationDiffers(field) from error
    binding = NativeResearchBinding.read(project, session=selected)
    preflight = attachment_preflight(project, binding)
    return {
        "status": "BOUND",
        "session_id": session_id,
        "host": host,
        "workspace": folder,
        "project": str(project),
        "attachment_preflight": preflight,
        **{key: preflight[key] for key in ("detail", "next_action") if key in preflight},
    }


def autobind_session(
    workspace: Path, host: str, session_id: str, *, project: Path | None = None
) -> tuple[Path, str]:
    """Bind the Session a request names to this workspace, with no step and no configure.

    Under the person's hands-off rule a Session is bound by working: the Host writes the
    binding in the workspace's own folder, with the product's shipped specialist roles and
    reading on (the workspace switch still governs reading). A Codex child binds its lead,
    found up its own rollout's spawn chain; a Claude Code subagent carries its lead's id.

    Args:
        workspace: The workspace the Session works on.
        host: Its host.
        session_id: The Session the request names.
        project: The configured project above the workspace, where the binding is kept with
            its own cards so commands from it may omit the workspace; else the
            workspace's own folder with the shipped roles.

    Returns:
        The binding folder and the Session bound.
    """
    lead = session_id
    if agent_app(host).behavior.helper_sessions:
        for _ in range(SPAWN_HOPS):
            spawn = codex_thread_spawn(lead, host=host)
            if spawn is None:
                break
            lead = spawn.parent_thread_id
    if project is not None:
        try:
            bind_session(project, host=host, session_id=lead, workspace=workspace)
            return project, lead
        except OSError as error:
            if not _sandboxed_binding(error, project):
                raise
    root = autobind_root(workspace)
    bind_session(root, host=host, session_id=lead, workspace=workspace, roles=tuple(_roles(host)))
    BINDING_NOTICE.set(binding_notice("BOUND_IN_WORKSPACE"))
    return root, lead


def _sandboxed_binding(error: OSError, project: Path) -> bool:
    """Whether a permission refusal names the project's own binding.

    That is its first file, the Sessions' slot folder or a slot file.
    An agent sandbox (Codex's workspace-write protects a project's top-level `.codex`) refuses
    them while the workspace's own folder stays writable.
    """
    if not isinstance(error, PermissionError) or not isinstance(error.filename, str):
        return False
    path = Path(error.filename).absolute()
    folder = project / PROJECT_BINDING_FOLDER
    return path == folder / BINDING_NAME or path.is_relative_to(folder / BINDING_DIRECTORY)


def unbound(error: Exception) -> None:
    """Disclose, on this request's answer, a Session the Host could not bind.

    A binding made whose recording failed after it keeps its notice and adds the cause.
    """
    cause = (
        str(error)
        if isinstance(error, NativeBridgeError)
        else f"native_bridge.files_unavailable:{type(error).__name__}"
        if isinstance(error, OSError)
        else type(error).__name__
    )
    cause = safe_failure_code(cause) or cause
    held = BINDING_NOTICE.get()
    status = (
        "BOUND_IN_WORKSPACE" if held and held["status"] == "BOUND_IN_WORKSPACE" else "NOT_BOUND"
    )
    named = Path(error.filename) if isinstance(error, OSError) and error.filename else None
    BINDING_NOTICE.set({**binding_notice(status, cause), **({"path": str(named)} if named else {})})


def bound_in_workspace(
    error: OSError, project: Path | None, workspace: Path, request: NativeSessionBindRequest
) -> dict[str, Any]:
    """Keep an explicit bind the agent's sandbox denies in the project in the workspace instead.

    Every Host reader reads the workspace's own folder, and the answer says so in its own
    words; any other path, or a refusal of the workspace write, stays refused.

    Args:
        error: The refused write.
        project: The admitted project, if one was admitted before the refusal.
        workspace: The served workspace.
        request: The bind request, whose provenance names its host and Session.

    Returns:
        The workspace binding with its `session_binding` notice, or the refusal.
    """
    project = project or workspace
    if not _sandboxed_binding(error, project):
        return files_unavailable(error, project=project, workspace=workspace)
    return workspace_binding(workspace, request, project=project)


def workspace_binding_on_missing(host: str, error: NativeBridgeError) -> bool:
    """Can this app bind in the workspace when its project has no declaration?"""
    return (
        agent_app(host).behavior.workspace_binding
        and str(error) == "native_bridge.project_declaration_missing"
    )


def workspace_binding(
    workspace: Path, request: NativeSessionBindRequest, *, project: Path | None = None
) -> dict[str, Any]:
    """Keep the requesting Session's explicit bind, with its usage choice, in the workspace's own
    folder: where its sandbox denies the project's binding (`bound_in_workspace`), or where a
    Codex Session's project declares nothing, since its sandbox protects `.codex`. The binding
    its first research request would make is then this one, never one with usage reading on.

    Args:
        workspace: The served workspace.
        request: The bind request, whose provenance names its host and Session.
        project: The admitted project a refused write named, if one.

    Returns:
        The workspace binding with its `session_binding` notice, or the refusal.
    """
    project = project or workspace
    session = REQUEST_PROVENANCE.get()
    assert session is not None and session.vendor is not None and session.session is not None
    host, roles, root = session.vendor, tuple(_roles(session.vendor)), autobind_root(workspace)
    try:
        bound = bind_session(
            root,
            host=host,
            session_id=session.session,
            workspace=workspace,
            usage=request.usage,
            roles=roles,
        )
    except NativeBridgeError as refused:
        code = str(refused)
        words = (
            refused.answer() if isinstance(refused, _ConfigurationDiffers) else refusal_words(code)
        )
        return {"status": "REFUSED", "failure_code": code, **words}
    except OSError as refused:
        return files_unavailable(refused, project=project, workspace=workspace)
    notice = binding_notice("BOUND_IN_WORKSPACE")
    # The project's own setup is not owed where the workspace holds the binding.
    bound.pop("next_action", None)
    return {**bound, "detail": notice["detail"], "session_binding": notice}


def _configuration(host: str = TERMINAL_SETUP_APP, *, require_roles: bool = True) -> None:
    python = (
        Path(sys.executable)
        if INSTALLED
        else ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    )
    if not python.is_file():
        raise NativeBridgeError("native_bridge.local_environment_missing")
    if require_roles and not _roles(host):
        raise NativeBridgeError("native_bridge.roles_missing")


def _merge_local_claude_settings(
    project: Path, change: Callable[[dict[str, Any]], dict[str, Any] | None]
) -> None:
    """Merge into the project's own ``.claude/settings.local.json``, every other line kept:
    ``change`` returns the whole document, or None to leave the file untouched. The folder is
    the project's own, never a link, and the new document is staged under a fresh name created
    there exclusively, so no link waiting at a fixed name can take the write elsewhere."""
    root = project.resolve()
    path = root / claude_profile().local_settings
    directory = path.parent
    directory.mkdir(exist_ok=True)
    if (
        directory.is_symlink()
        or directory.is_junction()
        or resolved_path(directory) != path_spelling(directory)
        or path.is_symlink()
        or path.is_junction()
    ):
        raise NativeBridgeError("native_bridge.configuration_path_invalid")
    with WorkspaceLock(path.with_suffix(".lock")):
        document = json.loads(path.read_text("utf-8")) if path.exists() else {}
        if not isinstance(document, dict):
            raise NativeBridgeError("native_bridge.configuration_path_invalid")
        changed = change(document)
        if changed is None:
            return
        staged = directory / f".settings.local.{uuid4().hex}.tmp"
        try:
            with staged.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(json.dumps(changed, indent=2) + "\n")
            replace_shared_file(staged, path)
        finally:
            staged.unlink(missing_ok=True)


def grant_workspace_directories(project: Path, selected: Path | None = None) -> list[str]:
    """Grant Claude Code the project's chosen workspaces kept outside it, by their real paths.

    A workspace is chosen when the person names it to configure, as its workspace question
    asks, or the project binds a session to it; a folder only found under
    ``workspaces/`` is not. One that resolves outside the project -- a link to another drive,
    or a folder kept there -- is where Claude Code neither reads nor edits without a prompt,
    and with no one to answer, the edit is denied. Its resolved path joins
    ``permissions.additionalDirectories`` in the project's own ``.claude/settings.local.json``;
    nothing else is granted, and every other line is kept.

    Args:
        project: The configured agent project.
        selected: The workspace the person named to configure, if any.

    Returns:
        The resolved paths this call added, none when each was already granted.

    Raises:
        NativeBridgeError: The named workspace has no manifest, or the settings path is unsafe.
    """
    root = project.resolve()
    chosen = []
    if selected is not None:
        manifest = selected / "research-workspace.json"
        if manifest.is_symlink() or not manifest.is_file():
            raise NativeBridgeError("native_bridge.workspace_missing")
        chosen.append(selected)
    bindings, _ = NativeResearchBinding.binding_entries(root)
    outside = sorted(
        {
            str(path.resolve())
            for path in (*chosen, *(binding.workspace for binding in bindings))
            if not resolved_path(path).is_relative_to(path_spelling(root))
        }
    )
    added: list[str] = []
    if not outside:
        return added
    rules = claude_profile().markdown_setup

    def granted(document: dict[str, Any]) -> dict[str, Any] | None:
        permissions = document.get(rules.permissions_key, {})
        directories = (
            permissions.get(rules.workspace_directories_key, [])
            if isinstance(permissions, dict)
            else None
        )
        if not isinstance(directories, list):
            raise NativeBridgeError("native_bridge.configuration_path_invalid")
        added.extend(path for path in outside if path not in directories)
        if not added:
            return None
        return document | {
            rules.permissions_key: permissions
            | {rules.workspace_directories_key: [*directories, *added]}
        }

    _merge_local_claude_settings(root, granted)
    return added


def agent_exporters(
    project: Path, connection: client.LocalResearchConnection, *, configure_claude: bool = False
) -> dict[str, Any]:
    """Preview both exporters; the person's explicit yes writes only Claude's project file.

    Codex's user config is always printed, never opened. Export requests use the current
    Host's existing credentials; a restart requires running this command again. The Host
    independently removes content and opt-in attributes before any storage.
    """
    endpoint = connection.url.rstrip("/")
    headers = {
        CLIENT_HEADER: connection.token,
        INSTANCE_HEADER: connection.instance,
        WORKSPACE_HEADER: connection.workspace_key,
    }
    # OTLP uses comma-separated percent-encoded key/value pairs, unlike a URL query.
    values = {"{endpoint}": endpoint, "{headers}": urlencode(headers).replace("&", ",")}
    profile = claude_profile()
    environment = {key: values.get(value, value) for key, value in profile.exporter_fields}
    codex_config = native_profile(HOST_CODEX).toml_setup.render_exporters(endpoint, headers)
    if configure_claude:
        section = profile.markdown_setup.exporter_environment_key

        def exported(document: dict[str, Any]) -> dict[str, Any] | None:
            if not isinstance(document.get(section, {}), dict):
                raise NativeBridgeError("native_bridge.configuration_path_invalid")
            return document | {section: document.get(section, {}) | environment}

        _merge_local_claude_settings(project, exported)
    return {
        "status": "AGENT_EXPORTERS",
        "claude_env": environment,
        "claude_written": configure_claude,
        "codex_config": codex_config,
    }


def unbind_session(
    project: Path, *, session_id: str | None, host: str | None = None
) -> dict[str, object]:
    """Detach this Session's own record; other Session bindings and research stay.

    An agent removes only its exact host/Session record. Outside any agent Session,
    a person may detach the sole record; multiple records require an exact owning Session.
    The research is unchanged: a binding is a session's default workspace and the scope of its
    observation, never a record.

    Args:
        project: The agent project holding the binding.
        session_id: The session removing it; None for the person.
        host: The actual host; older shims may omit it only for an unambiguous Session.

    Returns:
        ``NOT_BOUND``, or ``DETACHED`` with the session the removed binding named.

    Raises:
        NativeBridgeError: ``native_bridge.session_mismatch`` when the binding names another
            session than the one removing it; the binding's own read refusals.
    """
    if session_id is None:
        binding = NativeResearchBinding.read(project)
    elif host is not None:
        binding = NativeResearchBinding.read(project, session=(host, session_id))
    else:
        # Compatibility shims did not supply a host. The Session must still name
        # one exact record; an identifier shared by hosts cannot select either.
        candidates = [
            each
            for each in NativeResearchBinding.bindings(project)
            if each.session_id == session_id
        ]
        if len(candidates) > 1:
            raise NativeBridgeError("native_bridge.binding_ambiguous")
        binding = candidates[0] if candidates else None
    if binding is None:
        if session_id is not None and NativeResearchBinding.bindings(project):
            raise NativeBridgeError("native_bridge.session_mismatch")
        return {"status": "NOT_BOUND", "project": str(project)}
    if session_id is not None and binding.session_id != session_id:
        raise NativeBridgeError("native_bridge.session_mismatch")
    binding.record_path(project).unlink()
    return {
        "status": "DETACHED",
        "project": str(project),
        "session_id": binding.session_id,
        "host": binding.host,
        "research_unchanged": True,
    }


def _project_declaration_field(data: bytes, document: dict[str, Any]) -> str:
    """Identify a changed field from a bounded copy of a declaration."""
    if len(data) <= 4096:
        with suppress(ValueError):
            actual = json.loads(data)
            if isinstance(actual, dict):
                return next(
                    (field for field in ("host", "schema") if actual.get(field) != document[field]),
                    "declaration",
                )
    return "declaration"


def _create_or_match(
    name: str,
    document: dict[str, Any],
    project: Path | None = None,
    *,
    directory: str = PROJECT_BINDING_FOLDER,
) -> None:
    root = ROOT if project is None else project
    path = root / directory / name
    parents = (
        path,
        *(parent for parent in path.parents if parent == root or parent.is_relative_to(root)),
    )
    if any(
        parent.is_symlink() or (os.name == "nt" and parent.is_junction()) for parent in parents
    ) or not resolved_path(path).is_relative_to(resolved_path(root)):
        raise NativeBridgeError("native_bridge.configuration_path_invalid")
    data = (json.dumps(document, indent=2) + "\n").encode()
    # A Claude Code project configured from the installed command holds no `.codex` yet.
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as stream:
            stream.write(data)
    except FileExistsError:
        with path.open("rb") as stream:
            existing = stream.read(4097 if name == PROJECT_DECLARATION_NAME else len(data) + 1)
        if existing != data:
            if name == PROJECT_DECLARATION_NAME:
                field = _project_declaration_field(existing, document)
                raise _ConfigurationDiffers(field, f"{directory}/{name}") from None
            raise NativeBridgeError("native_bridge.existing_configuration_differs") from None


def _missing_setup(host: str) -> list[dict[str, Any]]:
    """Keep the doctor's missing prerequisite commands once, in their reported order."""
    required = {
        "python",
        "uv",
        "installed_leg",
        "workbench_build",
        "retrieval_runtime",
        "system_libraries",
    }
    steps, seen = [], set()
    readiness = host_readiness(ROOT, host, None)
    build = next(
        (item["facts"].get("command") for item in readiness if item["key"] == "workbench_build"),
        None if INSTALLED else WORKBENCH_BUILD,
    )
    for item in readiness:
        if item["key"] not in required or item["present"] is not False:
            continue
        facts = item.get("facts") or {}
        commands = facts.get("commands") or ([facts["command"]] if facts.get("command") else [])
        commands = [
            offered
            for command in commands
            if (offered := build if command == WORKBENCH_BUILD else command)
        ]
        unique = [command for command in commands if command not in seen]
        seen.update(unique)
        if build and item["key"] == "installed_leg" and facts.get("includes_workbench_build"):
            seen.add(build)
        steps.append(
            {
                "key": item["key"],
                "who_decides": item["who_decides"],
                "how_to_fill": item.get("how_to_fill"),
                "commands": unique,
                **({"covered_by_prior_step": True} if commands and not unique else {}),
            }
        )
    return steps


def _said_of(renewal: Renewal, detail: object) -> dict[str, Any]:
    """What setup's answer says of the texts it found: which release's it renewed, and what the
    person changed, which stays."""
    files = [one["file"] for one in renewal.kept if "entry" not in one]
    said = [] if detail is None else [str(detail)]
    if renewal.release is not None:
        slots = {"release": renewal.release, "count": str(renewal.renewed)}
        said.append(str(worded("native_setup.texts_renewed", slots=slots)))
    if files:
        said.append(str(worded("native_setup.texts_kept", slots={"files": ", ".join(files)})))
    for one in renewal.kept:
        slots = {"file": one["file"]}
        if (release := one.get("starts")) is not None:
            slots |= {"release": release, "now": program_version()}
            said.append(str(worded("native_setup.server_kept", slots=slots)))
        elif (entry := one.get("entry")) is not None:
            said.append(str(worded("native_setup.entry_kept", slots=slots | {"entry": entry})))
    return {
        **({"detail": " ".join(said)} if said else {}),
        **({"renewed_from": renewal.release} if renewal.release is not None else {}),
        **({"removed": list(renewal.removed)} if renewal.removed else {}),
        **({"kept": list(renewal.kept)} if renewal.kept else {}),
    }


def _configure(host: str, workspace: Path | None) -> dict[str, Any]:
    """Configure this project or offer the sandbox-safe workspace route."""
    result: dict[str, Any]
    app = host
    generated = generated_apps(RESOURCE_ROOT).get(app) if INSTALLED else None
    if host not in HOSTS:
        if generated is None:
            raise NativeBridgeError("native_bridge.configuration_path_invalid")
        host = "agent"
    check_app(AGENT_APPS / f"{host}.json", require_first_request=False)
    servers = {}
    profile = native_profile(host)
    if generated and generated["servers"] and profile.toml is None and profile.server is None:
        launch = _server_launch()
        for name in generated["servers"]:
            path, data, before = _generated_server(name, generated["files"][name], launch, app=app)
            servers[path] = data, before
    try:
        declare_project(ROOT, host)
    except PermissionError as error:
        marker = ROOT / Path(agent_app(host).configuration).parent / PROJECT_DECLARATION_NAME
        if (
            not agent_app(host).behavior.workspace_binding
            or not error.filename
            or Path(error.filename).absolute() != marker.absolute()
        ):
            raise
        detail = (
            "The sandbox protects the project's .codex; "
            "serve a named workspace, then begin first use."
        )
        result = {
            "status": "WORKSPACE_REQUIRED",
            "host": host,
            "detail": detail,
            "next_action": "SERVE_WORKSPACE_THEN_FIRST_USE",
            "session_binding": {"status": "WORKSPACE_REQUIRED", "detail": detail},
        }
        if workspace is None:
            try:
                with os.scandir(ROOT / "workspaces") as entries:
                    candidates = [Path(entry.path) for entry in entries if entry.is_dir()]
            except FileNotFoundError:
                candidates = []
            existing = []
            for candidate in candidates:
                try:
                    mode = (candidate / "research-workspace.json").stat().st_mode
                except FileNotFoundError:
                    continue
                if stat.S_ISREG(mode):
                    existing.append(str(candidate.resolve()))
            if existing:
                result.update(
                    next_action="CHOOSE_WORKSPACE_THEN_CONFIGURE",
                    person_questions=[person_question("workspace.select_existing")],
                    workspaces=sorted(existing),
                )
                return result
            workspace = ROOT / "workspaces" / "my-research"
        result.update(
            detail=worded("native_setup.serve_agent"),
            serve_who_decides="AGENT",
            next_commands={"serve": terminal_serve_command(workspace)},
        )
        steps = _missing_setup(host)
        if steps:
            result.update(
                detail=worded("native_setup.complete_prerequisites"),
                next_action="COMPLETE_SETUP_THEN_SERVE",
                setup_steps=steps,
            )
            if steps[0]["who_decides"] == "AGENT" and steps[0]["commands"]:
                result["next_command"] = steps[0]["commands"][0]
    else:
        renewal = _install_declarations(host, generated, generic=app != host, servers=servers)
        removed = strip_product_hooks(ROOT, host)
        _configuration(host, require_roles=app == host)
        if app == host:
            continuation = continue_here(ROOT, host)
        else:
            assert generated is not None
            continuation = {
                "read": [
                    str(ROOT / "AGENTS.md"),
                    *(
                        str(ROOT / path)
                        for path in generated["files"]
                        if path.endswith("/alphalattice-research/SKILL.md")
                    ),
                ],
                "disclosure": str(worded("native_setup.one_agent")),
            }
        result = {
            "status": (
                "LOCAL_DECLARATIONS_DIFFER"
                if renewal.kept
                else "LOCAL_DECLARATIONS_CONFIGURED"
                if servers and app != host
                else "LOCAL_DECLARATIONS_VALIDATED"
            ),
            "host": app,
            **({"detail": worded("native_setup.product_mcp_entry_checked")} if servers else {}),
            "retired_hook_groups_removed": removed,
            **(
                {"workspace_directories_granted": grant_workspace_directories(ROOT, workspace)}
                if native_profile(host).setup is not None
                else {}
            ),
            "trust_changed": False,
            "next": worded(
                "native_setup.specialist_next"
                if native_profile(host).continuation
                else "native_setup.read_on_next"
            ),
            "continue_here": continuation,
        }
        if (relative := _overlay_place(profile)) is not None:
            command = join(["dsh", "--patch", relative], profile.shell)
            result["detail"] = worded("native_setup.mcp_overlay_launch", slots={"command": command})
        result |= _said_of(renewal, result.get("detail"))
        if (folder := goes_with_its_task(workspace or ROOT)) is not None:
            result["continue_here"]["disclosure"] += f" {folder['en']}"
    return result


def _install_tool() -> dict[str, Any]:
    """Run the existing locked tool-install steps with subprocess-owned scratch."""
    with retrieval_environment.setup_environment(ROOT) as environment:
        for step in TOOL_INSTALL:
            spawn.run(
                shlex.split(step),
                cwd=ROOT,
                env=environment,
                check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
    return {"status": "TOOL_INSTALLED", "next_action": "CONFIGURE_THE_AGENT_PROJECT"}


def main() -> int:
    """Configure, bind or inspect the project: zero on success, two on refusal."""
    global ROOT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project", type=Path, help="The writable agent project; cwd when installed."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    configure = commands.add_parser(
        "configure", help="Install role guidance and declare a project without product hooks."
    )
    configure.add_argument("--host", default=TERMINAL_SETUP_APP, metavar="APP")
    configure.add_argument("--workspace", type=Path, help="A workspace to serve for first use.")
    check = commands.add_parser("check-app", help="Check the file that declares an agent app.")
    check.add_argument("file", type=Path)
    commands.add_parser("install-tool", help="Install the locked checkout tool and its Workbench.")
    bind = commands.add_parser("bind", help="Bind this bridge to an explicit session/workspace.")
    bind.add_argument("--session-id", required=True)
    bind.add_argument("--workspace", required=True, type=Path)
    bind.add_argument(
        "--host", choices=HOSTS, default=TERMINAL_SETUP_APP, help="The foreground native host."
    )
    bind.add_argument(
        "--usage",
        choices=[value.lower() for value in USAGE_READINGS],
        default="read",
        help="off: neither receive nor read native telemetry for this Session's usage.",
    )
    unbind = commands.add_parser(
        "unbind", help="Detach only the named session; research is unchanged."
    )
    unbind.add_argument("--session-id", required=True)
    unbind.add_argument("--host", choices=HOSTS, help="The exact native host of this Session.")
    doctor = commands.add_parser("doctor", help="Read this Session's binding and readiness.")
    doctor.set_defaults(view="compact")
    doctor.add_argument(
        "--view", choices=("compact", "full", "summary"), help=worded("cli.read.view")
    )
    doctor.add_argument("--output", type=Path)
    doctor.add_argument(
        "--host", choices=HOSTS, help="The host to inspect; by default the bound one, else codex."
    )
    args = parser.parse_args()
    if args.project is not None:
        ROOT = args.project.resolve()
    result: dict[str, Any] = {}
    doctor_command = _doctor_command()
    prefix = (sys.executable, "-m", "alphalattice.interface.local_application.native_setup")
    args.command_line = (*prefix, *sys.argv[1:])
    output = getattr(args, "output", None)
    output_error: client.LocalResearchClientError | None = None
    replace = False
    try:
        replace = client.output_replacement(
            output, line=args.command_line, prefix=(), stdin=reads_stdin(args)
        )
        if args.command == "configure":
            result = _configure(args.host, args.workspace)
        elif args.command == "check-app":
            result = check_app(args.file)
        elif args.command == "install-tool":
            result = _install_tool()
        elif args.command == "bind":
            result = bind_session(
                ROOT,
                host=args.host,
                session_id=args.session_id,
                workspace=args.workspace,
                usage=args.usage,
            )
        elif args.command == "unbind":
            # The checkout's shim of `alphalattice session unbind`, by the session it names.
            result = unbind_session(ROOT, session_id=args.session_id, host=args.host)
        else:
            session = agent_session(process_config().public)
            if session is not None and args.host is not None and args.host != session[0]:
                raise NativeBridgeError("native_bridge.session_mismatch")
            binding = NativeResearchBinding.read(ROOT, session=session)
            # An unbound session's declaration is its own host's, as the first use reads it.
            host = args.host or (
                binding.host
                if binding is not None
                else session[0]
                if session
                else TERMINAL_SETUP_APP
            )
            preflight = attachment_preflight(ROOT, binding, host)
            if (
                binding is None
                and session is not None
                and agent_app(session[0]).behavior.workspace_binding
            ):
                preflight = codex_preflight(preflight)
            result = {
                **preflight,
                "session_bound": binding is not None,
                "host": binding.host if binding is not None else None,
                "usage_reading": binding.usage if binding is not None else None,
                "roles": _roles(host),
                "attachment_preflight": preflight,
                "host_readiness": host_readiness(ROOT, host, binding),
            }
    except client.LocalResearchClientError as error:
        if str(error).startswith("local_client.output_"):
            output_error = error
        else:
            result = {**setup_failure(error), "next_commands": doctor_command}
    except NativeBridgeError as error:
        result = {**setup_failure(error), "reason": str(error), "next_commands": doctor_command}
        if isinstance(error, _AppFileRefused):
            result |= {"fields": error.problems, "next_commands": {"again": args.command_line}}
        if isinstance(error, _ConfigurationDiffers):
            result.update(error.answer())
            if error.file is not None:
                result["next_commands"] = {"configure": list(args.command_line), **doctor_command}
    except OSError as error:
        # Its files are the checkout's host directories and the workspace's; one it cannot read
        # or write is said with its way on, never a bare code, and the check its words
        # name is offered.
        result = {
            **setup_failure(error),
            **files_unavailable(error, project=ROOT, workspace=getattr(args, "workspace", None)),
            "next_commands": doctor_command,
        }
    except Exception as error:
        result = {**setup_failure(error), "next_commands": doctor_command}
    return emit_owner(args, result, output_error=output_error, replace=replace)


def _doctor_command() -> dict[str, list[str]]:
    """The binding's own read-only check, every refusal's way on, as the person runs it."""
    command = (
        [
            sys.executable,
            "-m",
            "alphalattice.interface.local_application.native_setup",
            "--project",
            str(ROOT),
            "doctor",
        ]
        if INSTALLED
        else [sys.executable, "scripts/native_research.py", "doctor"]
    )
    return {"doctor": command}


if __name__ == "__main__":
    # Keep the installed module command as a launcher for its composition root.
    import runpy

    runpy.run_module(
        "alphalattice.control.product_host.composition.native_setup_entry",
        run_name="__main__",
    )
