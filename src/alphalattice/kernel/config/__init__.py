"""Configuration access."""

from collections.abc import Callable
from functools import wraps
from pathlib import Path
from tempfile import TemporaryDirectory

from .agent_hosts import (
    AGENT_APPS,
    AGENT_HOSTS,
    HOST_ITSELF,
    LEGACY_BINDING_APP,
    PROJECT_BINDING_FOLDER,
    PROJECT_DECLARATION_NAME,
    PROJECT_DECLARATION_SCHEMA,
    TERMINAL_REVIEW_APP,
    TERMINAL_SETUP_APP,
    UNNAMED,
    AgentHost,
    AppBehavior,
    agent_app,
    app_behavior,
    app_declaration_problems,
    declared_agent_hosts,
    declared_host,
    longest_wait,
    mcp_client_app,
    one_agent,
    project_declared,
    windows_shell_app,
)
from .port import (
    BACKUP_ROOT_ENV,
    CACHE_ROOT_ENV,
    CPU_SHARE,
    DATA_ROOT_ENV,
    HOST_RESIDENT_ENV,
    ROOTS_EXPLICIT_ENV,
    Change,
    Config,
    ConfigEvent,
    ConfigPort,
    RootRefusedError,
    RootUnpinnedError,
    RootUnresolvableError,
    Secret,
    Settings,
    backup_root,
    cache_root,
    consume_secret,
    current,
    data_root,
    declare,
    declare_native_startup,
    native_override,
    override,
    pinned_root,
    process_override,
    roots_explicit,
    users_data_root,
    using,
)

__all__ = [
    "AGENT_APPS",
    "AGENT_HOSTS",
    "BACKUP_ROOT_ENV",
    "CACHE_ROOT_ENV",
    "CPU_SHARE",
    "DATA_ROOT_ENV",
    "HOST_ITSELF",
    "HOST_RESIDENT_ENV",
    "LEGACY_BINDING_APP",
    "PROJECT_BINDING_FOLDER",
    "PROJECT_DECLARATION_NAME",
    "PROJECT_DECLARATION_SCHEMA",
    "ROOTS_EXPLICIT_ENV",
    "TERMINAL_REVIEW_APP",
    "TERMINAL_SETUP_APP",
    "UNNAMED",
    "AgentHost",
    "AppBehavior",
    "Change",
    "Config",
    "ConfigEvent",
    "ConfigPort",
    "RootRefusedError",
    "RootUnpinnedError",
    "RootUnresolvableError",
    "Secret",
    "Settings",
    "agent_app",
    "app_behavior",
    "app_declaration_problems",
    "backup_root",
    "cache_root",
    "consume_secret",
    "current",
    "data_root",
    "declare",
    "declare_native_startup",
    "declared_agent_hosts",
    "declared_host",
    "longest_wait",
    "maintainer_entry",
    "mcp_client_app",
    "native_override",
    "one_agent",
    "override",
    "pinned_root",
    "process_override",
    "project_declared",
    "roots_explicit",
    "users_data_root",
    "using",
    "windows_shell_app",
]


_MAINTAINER_ROOTS = {
    DATA_ROOT_ENV: "data",
    BACKUP_ROOT_ENV: "backup",
    CACHE_ROOT_ENV: "cache",
}


def maintainer_entry[**P, R](main: Callable[P, R]) -> Callable[P, R]:
    """Pin missing product roots for this invocation. Its children inherit the same roots."""

    @wraps(main)
    def run(*args: P.args, **kwargs: P.kwargs) -> R:
        configured = current()
        missing = {
            key: folder
            for key, folder in _MAINTAINER_ROOTS.items()
            if not configured.get(key, "").strip()
        }
        if not missing:
            return main(*args, **kwargs)
        with TemporaryDirectory(prefix="alphalattice-maintainer-") as scratch:
            values = {key: str(Path(scratch) / folder) for key, folder in missing.items()}
            with process_override(Change("maintainer-write-roots", values), native=True):
                return main(*args, **kwargs)

    return run
