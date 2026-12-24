"""Configuration access."""

from collections.abc import Callable
from functools import wraps
from pathlib import Path
from tempfile import TemporaryDirectory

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
    using,
)

__all__ = [
    "BACKUP_ROOT_ENV",
    "CACHE_ROOT_ENV",
    "CPU_SHARE",
    "DATA_ROOT_ENV",
    "HOST_RESIDENT_ENV",
    "ROOTS_EXPLICIT_ENV",
    "Change",
    "Config",
    "ConfigEvent",
    "ConfigPort",
    "RootRefusedError",
    "RootUnpinnedError",
    "RootUnresolvableError",
    "Secret",
    "Settings",
    "backup_root",
    "cache_root",
    "consume_secret",
    "current",
    "data_root",
    "declare",
    "declare_native_startup",
    "maintainer_entry",
    "native_override",
    "override",
    "pinned_root",
    "process_override",
    "roots_explicit",
    "using",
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
