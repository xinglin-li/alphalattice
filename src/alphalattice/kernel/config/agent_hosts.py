"""The agent apps this release works with, as each one's own declaration names it.

An app is one file, `control/product_host/plugins/agent_apps/<id>.json`, which the plugin registry
verifies and types (`HostProfile`). What a command's console, the environment port and the Host's
records need of every app stands here, read from the same files without the registry: adding an
app adds its file, and no list of names beside it.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Final, Literal, NamedTuple

AGENT_APPS: Final = (
    Path(__file__).parents[2] / "control" / "product_host" / "plugins" / "agent_apps"
)
"""The folder of the files, one an app."""

UNNAMED: Final = "agent"
"""An undeclared app has only the generic app's capabilities."""

LEGACY_BINDING_APP: Final = "codex"
"""An app-less binding predates per-app records and was written for this app."""

TERMINAL_SETUP_APP: Final = "codex"
"""The original, still supported setup command in a bare terminal selects this installer."""

HOST_ITSELF: Final = "HOST"
"""Where a Task's record names the app that asked for it, the Host itself: nobody asked."""

TERMINAL_REVIEW_APP: Final = "claude-code"
"""Historical prompts in a bare terminal use this app's helper call."""


@dataclass(frozen=True, slots=True)
class AppBehavior:
    """The decisions a caller can make from an app's declaration alone."""

    windows_server_start: str = ""
    windows_loopback_failure: str = ""
    windows_shell_precedence: bool = False
    mcp_client_prefixes: tuple[str, ...] = ()
    mcp_session_tools: bool = False
    noninteractive_mcp_hints: bool = False
    helper_sessions: bool = False
    native_answers: bool = False
    workspace_binding: bool = False
    track_session_requests: bool = False
    streams_shell_output: bool = False
    first_use_message: str = "first_use.begins_here"
    question_form: Literal["choices", "described_choices"] = "choices"
    cached_input_in_total: bool = False
    first_use_launch_message: str = ""
    background_notice: str = "native_setup.read_task_again"
    usage_notice_form: Literal["diagnostic", "answer"] = "diagnostic"
    skip_unobserved_goal_usage: bool = False
    usage_request_events: tuple[str, ...] = ()
    usage_completion_events: tuple[str, ...] = ()
    producer_aliases: tuple[str, ...] = ()


def app_behavior(value: object, default: AppBehavior = AppBehavior()) -> AppBehavior:
    """Read the optional app decisions. Both the bootstrap and plugin readers use this rule."""
    if isinstance(value, AppBehavior):
        return value
    if not isinstance(value, Mapping):
        raise ValueError("behavior must be an object")
    fields = {}
    for name, field in value.items():
        if name not in AppBehavior.__dataclass_fields__:
            raise ValueError(f"unknown app behavior: {name}")
        expected = getattr(default, name)
        if isinstance(expected, tuple):
            shape = r"[a-z][a-z0-9 -]*" if name == "mcp_client_prefixes" else r"[a-z][a-z0-9_.-]*"
            if not isinstance(field, (list, tuple)) or any(
                not isinstance(item, str) or not re.fullmatch(shape, item) for item in field
            ):
                raise ValueError(f"{name} must list declared names")
            field = tuple(field)
            if len(set(field)) != len(field):
                raise ValueError(f"{name} repeats a name")
        elif type(field) is not type(expected):
            raise ValueError(f"{name} must be {type(expected).__name__}")
        elif (
            isinstance(field, str)
            and name not in {"question_form", "usage_notice_form"}
            and (field or name == "first_use_message")
            and not re.fullmatch(r"[a-z][a-z0-9_.]+", field)
        ):
            raise ValueError(f"{name} must name a catalog entry")
        if name == "question_form" and field not in ("choices", "described_choices"):
            raise ValueError(f"unknown question form: {field}")
        if name == "usage_notice_form" and field not in ("diagnostic", "answer"):
            raise ValueError(f"unknown usage notice form: {field}")
        fields[name] = field
    return replace(default, **fields)


class AgentHost(NamedTuple):
    """What every reader may ask of one app; the names are its declaration's own fields, and one
    it leaves out is what the app does not do."""

    host_id: str
    title: str
    """The app's name as a person reads it."""
    session_variable: str
    """The environment variable that names the running session."""
    follow: str
    """How a session of it waits for work to end, in the words a follow's first line carries."""
    configuration: str
    """Its settings file in a project; the product's mark of the folder stands beside it."""
    start_member: str | None = None
    """The app's own call that starts a helper for one member's part, `{role}` its card. Without
    one the session's own agent does each part itself, one after another."""
    serve: str | None = None
    """How a session of it keeps a Host running where its shell ends a detached one; without one
    the start goes to a terminal."""
    home_variable: str | None = None
    """The environment variable that moves the app's own folder."""
    provider: str | None = None
    """Its models' provider, by its OpenTelemetry GenAI name (`gen_ai.provider.name`)."""
    producer_id: str | None = None
    """Whom the Host records as the producer of the usage the app reports."""
    usage_channel: str | None = None
    """The channel the app's own usage reaches the Host by."""
    behavior: AppBehavior = AppBehavior()
    display_message: str | None = None
    supports_wake: bool = False


def _catalog_folder() -> Path | None:
    """A checkout or a wheel has runtime catalogs. A source-only tool mirror has neither."""
    package = Path(__file__).resolve().parents[2]
    installed = package / "_runtime" / "config" / "registries"
    project = package.parents[1]
    if installed.is_dir():
        return installed
    if (project / "pyproject.toml").is_file():
        return project / "config" / "registries"
    return None


def _app_catalogs() -> tuple[dict[str, tuple[str, ...]], frozenset[str]] | None:
    """The bilingual messages with their declared arguments, and the refusal codes; None where
    there is no catalog. Whoever checks a declaration reads them, never a command's start."""
    folder = _catalog_folder()
    if folder is None:
        return None
    messages = json.loads((folder / "messages.json").read_bytes())["entries"]
    refusals = json.loads((folder / "refusals.json").read_bytes())["entries"]
    bilingual = {
        key: tuple(row["arguments"])
        for key, row in messages.items()
        if row.get("kind") == "MESSAGE"
        and all(isinstance(row.get("words", {}).get(locale), str) for locale in ("en", "zh-CN"))
    }
    return bilingual, frozenset(refusals)


def app_declaration_problems(
    name: str, app: AgentHost, others: Iterable[AgentHost], *, _bootstrap: bool = False
) -> list[tuple[str, str]]:
    """Check the declaration's shared fields in startup and the app authoring command."""
    folder = PurePosixPath(app.configuration).parent
    problems = []
    if not re.fullmatch(r"[a-z][a-z0-9-]*", app.host_id):
        problems.append(("host_id", "takes small letters, digits and hyphens, a letter first"))
    elif app.host_id != name:
        problems.append(("host_id", f"is not the file's name, {name}"))
    if folder == PurePosixPath():
        problems.append(("configuration", "names a file in the app's own folder of the project"))
    if app.supports_wake and not app.behavior.track_session_requests:
        problems.append(
            ("supports_wake", "requires behavior.track_session_requests to settle wakes")
        )
    for other in others:
        if other.session_variable == app.session_variable:
            problems.append(("session_variable", f"already names the sessions of {other.title}"))
        if PurePosixPath(other.configuration).parent == folder:
            problems.append(("configuration", f"is in the folder that marks {other.title}"))
        overlap = set(app.behavior.mcp_client_prefixes) & set(other.behavior.mcp_client_prefixes)
        if overlap:
            problems.append(
                ("behavior.mcp_client_prefixes", f"{min(overlap)!r} already names {other.title}")
            )
    if _bootstrap:
        return problems
    catalogs = _app_catalogs()
    if catalogs is None:
        raise ValueError("The app declarations need the release's message and refusal catalogs")
    messages, refusals = catalogs
    references = {
        "behavior.windows_server_start": app.behavior.windows_server_start or None,
        "behavior.first_use_message": app.behavior.first_use_message,
        "behavior.first_use_launch_message": app.behavior.first_use_launch_message or None,
        "behavior.background_notice": app.behavior.background_notice or None,
        "display_message": app.display_message,
    }
    for field, value in references.items():
        if value is None:
            continue
        arguments = messages.get(value)
        if arguments is None:
            problems.append((field, f"{value!r} is no bilingual message"))
        elif arguments:
            problems.append((field, f"{value!r} requires arguments: {', '.join(arguments)}"))
    if (code := app.behavior.windows_loopback_failure) and code not in refusals:
        problems.append(("behavior.windows_loopback_failure", f"{code!r} is no refusal code"))
    return problems


def declared_agent_hosts(
    folder: Path = AGENT_APPS, *, _bootstrap: bool = False
) -> Mapping[str, AgentHost]:
    """Every app `folder` declares by its id, in the order of their ids.

    Raises:
        ValueError: a file is no JSON, or lacks a field every app has; both are named.
    """
    found: dict[str, AgentHost] = {}
    generic = folder / f"{UNNAMED}.json"
    try:
        defaults = app_behavior(json.loads(generic.read_bytes()).get("behavior", {}))
    except (AttributeError, OSError, TypeError, ValueError) as error:
        raise ValueError(f"The agent app's file {generic.name} cannot be read: {error}") from error
    for path in sorted(folder.iterdir()):
        if path.suffix != ".json":
            continue
        try:
            profile = json.loads(path.read_bytes())
            behavior = app_behavior(profile.get("behavior", {}), defaults)
            app = AgentHost(
                **{
                    name: profile[name]
                    for name in AgentHost._fields
                    if name in profile and name != "behavior"
                },
                behavior=behavior,
            )
            if problems := app_declaration_problems(
                path.stem, app, found.values(), _bootstrap=_bootstrap
            ):
                raise ValueError("; ".join(f"{field} {problem}" for field, problem in problems))
            found[path.stem] = app
        except (AttributeError, OSError, TypeError, ValueError) as error:
            raise ValueError(f"The agent app's file {path.name} cannot be read: {error}") from error
    return MappingProxyType(found)


AGENT_HOSTS: Final[Mapping[str, AgentHost]] = declared_agent_hosts(_bootstrap=True)
"""The apps of this release. The messages and refusals their files name are held against the
catalogs by check-app and by the release's own tests: every command loads this module."""
PROJECT_BINDING_FOLDER: Final = ".codex"
"""The shared binding folder of existing projects, regardless of the bound app."""
PROJECT_DECLARATION_NAME: Final = "alphalattice-project.local.json"
"""The mark setup leaves beside an app's settings file: the one mark of a product project."""
PROJECT_DECLARATION_SCHEMA: Final = "alphalattice.native-project.v1"


def agent_app(host: object) -> AgentHost:
    """Describe a declared app or the safe generic app for an unrecognized id."""
    return AGENT_HOSTS.get(str(host), AGENT_HOSTS[UNNAMED])


def mcp_client_app(name: str | None) -> AgentHost:
    """The most specific declared prefix for a reported MCP client name."""
    client = (name or "").lower()
    matches = (
        (len(prefix), app)
        for app in AGENT_HOSTS.values()
        for prefix in app.behavior.mcp_client_prefixes
        if client == prefix or client.startswith((prefix + " ", prefix + "-", prefix + "_"))
    )
    return max(matches, key=lambda match: match[0], default=(0, agent_app(None)))[1]


def windows_shell_app(sessions: Mapping[str, str]) -> AgentHost:
    """The Windows shell that decides whether this invocation can start its own Host."""
    found = [agent_app(host) for host, session in sessions.items() if session.strip()]
    return next(
        (app for app in found if app.behavior.windows_shell_precedence),
        next((app for app in found if app.behavior.windows_server_start), agent_app(None)),
    )


def one_agent(host: object) -> bool:
    """Whether the app is declared to start no helpers, so its one agent does every part."""
    app = AGENT_HOSTS.get(str(host))
    return app is not None and app.start_member is None


def project_declared(folder: Path, configuration: str, host: str) -> bool:
    """Whether setup declared this folder a project of the app, by the mark it leaves beside the
    app's settings file (``configuration``).

    Raises:
        ValueError: a mark stands there that is not setup's own for this app: another app's,
            another schema's, no JSON, too large, or reached through a link.
    """
    settings = folder / configuration
    marker = settings.parent / PROJECT_DECLARATION_NAME
    if any(
        path.is_symlink() or (os.name == "nt" and path.is_junction())
        for path in (folder, settings.parent, settings, marker)
    ):
        raise ValueError("native_bridge.configuration_path_invalid")
    try:
        with marker.open("rb") as stream:
            data = stream.read(64 * 1024 + 1)
    except (FileNotFoundError, NotADirectoryError):
        return False
    if len(data) > 64 * 1024:
        raise ValueError("native_bridge.configuration_path_invalid")
    if json.loads(data) != {"schema": PROJECT_DECLARATION_SCHEMA, "host": host}:
        raise ValueError("native_bridge.configuration_path_invalid")
    return True


def longest_wait(host: object, usual: int) -> int:
    """The seconds one wait may take in the app, as its own words for a wait say; ``usual`` where
    they say none, and for no app."""
    app = AGENT_HOSTS.get(str(host))
    said = re.search(r"--max-wait (\d+)", app.follow) if app is not None else None
    return int(said[1]) if said else usual


def declared_host(value: str) -> str:
    """The id of an app this release declares, as a record's field admits it."""
    if value not in AGENT_HOSTS:
        raise ValueError("no agent host of this name is declared")
    return value
