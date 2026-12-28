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
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Final, NamedTuple

AGENT_APPS: Final = (
    Path(__file__).parents[2] / "control" / "product_host" / "plugins" / "agent_apps"
)
"""The folder of the files, one an app."""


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


def declared_agent_hosts(folder: Path = AGENT_APPS) -> Mapping[str, AgentHost]:
    """Every app `folder` declares by its id, in the order of their ids.

    Raises:
        ValueError: a file is no JSON, or lacks a field every app has; both are named.
    """
    found = {}
    for path in sorted(folder.iterdir()):
        try:
            profile = json.loads(path.read_bytes())
            found[path.stem] = AgentHost(
                **{name: profile[name] for name in AgentHost._fields if name in profile}
            )
        except (TypeError, ValueError) as error:
            raise ValueError(f"The agent app's file {path.name} cannot be read: {error}") from error
    return MappingProxyType(found)


AGENT_HOSTS: Final[Mapping[str, AgentHost]] = declared_agent_hosts()
"""The apps of this release."""
PROJECT_DECLARATION_NAME: Final = "alphalattice-project.local.json"
"""The mark setup leaves beside an app's settings file: the one mark of a product project."""
PROJECT_DECLARATION_SCHEMA: Final = "alphalattice.native-project.v1"
UNNAMED: Final = "agent"
"""The app nobody named: any agent that reads the project's guide and has a shell."""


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
    except FileNotFoundError:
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
