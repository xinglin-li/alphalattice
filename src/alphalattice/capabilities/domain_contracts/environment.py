"""The environment a result was computed in: provenance beside it, never its identity.

The interpreter, the platform and the installed library versions are read here (LAWS.md ID6).
A result records them beside itself and no identity folds them, so adding, removing or
upgrading a dependency moves no identity; whether it moves a number is answered by U0 on both
corpora, and the release locks the environment. A cache whose content they decide (an
embedding index) keeps them as its rebuild key.
"""

from __future__ import annotations

import importlib.metadata
import ntpath
import os
import platform
import sys
from collections.abc import Iterable, Iterator, Mapping
from functools import cache
from importlib import resources
from typing import Any

from alphalattice.kernel.config import CPU_SHARE
from alphalattice.kernel.config import current as process_config
from alphalattice.kernel.egress import (
    OFFLINE_SWITCH,
    held_offline,
    offline,
    running_held_offline,
)
from alphalattice.kernel.resources import (
    numerical_thread_counts,
    numerical_thread_limit,
    numerical_thread_pools,
)

FILE_TRUST_SWITCH = "ALPHALATTICE_FILE_TRUST"
"""The operator's file-trust switch: ``=0`` hashes every file on every read; unset, a file's digest
is trusted until its stamp changes."""

THREAD_SHARE = CPU_SHARE
"""The operator's thread share for each process: OpenMP's variable, which Arrow reads too."""


def thread_share(environment: Mapping[str, str] | None = None) -> int | None:
    """The threads the operator gives each process (`OMP_NUM_THREADS`), or None when it names none.

    A machine running many processes at once, as a test node does, sets it so that no process
    sizes a pool to every core. The product's DuckDB instances take it, as Arrow's CPU pool does,
    and a budget applied later never widens it (`reader_threads.apply_reader_threads`).

    Args:
        environment: The environment to read, the process's own when omitted.

    Returns:
        A positive count, or None when the variable is unset or not one positive integer.
    """
    if environment is None:
        return process_config().settings.cpu_cores
    value = environment.get(THREAD_SHARE, "").strip()
    return int(value) if value.isdigit() and int(value) > 0 else None


def duckdb_thread_config(environment: Mapping[str, str] | None = None) -> dict[str, int]:
    """A DuckDB instance's pools under the operator's share; empty when it names none.

    Both pools: its worker threads, and its async I/O pool, which DuckDB sizes to four times the
    cores in every instance (`async_threads`; 163 threads for one default instance on 32 cores,
    5 under a share of one, 11-19).
    """
    share = thread_share(environment)
    return {"threads": share, "async_threads": share} if share else {}


def file_trust(environment: Mapping[str, str] | None = None) -> bool:
    """Whether a file's digest is trusted until its stamp changes: the one reader of
    `ALPHALATTICE_FILE_TRUST`. Only ``0`` turns trust off, so every read hashes again."""
    if environment is None:
        return process_config().get(FILE_TRUST_SWITCH) != "0"
    return environment.get(FILE_TRUST_SWITCH) != "0"


def set_duckdb_pool_width(connection: Any, width: int) -> None:
    """Resize both pools of an existing instance through an owned cursor."""
    connection.execute("SET threads TO ?", (width,)).complete()
    connection.execute("SET async_threads TO ?", (width,)).complete()


def package_versions(names: Iterable[str]) -> tuple[tuple[str, str], ...]:
    """The installed version of each named distribution, by name; one not installed says so.

    Each distinct name is looked up once a process: the lookup scans the installed
    distributions' metadata, and a running process keeps the versions it imported.
    """
    return tuple((name, _installed_version(name)) for name in sorted(set(names)))


def python_series() -> str:
    """The interpreter's major and minor version (``3.14``), as an environment built for it is
    keyed: a patch release of the same series reads the same environment."""
    return f"{sys.version_info[0]}.{sys.version_info[1]}"


def ducklake_extensions() -> Iterator[tuple[str, str]]:
    """The two engine-matched extension binaries installed with the data extra, quoted for a
    `LOAD`. On Windows each is named by its extended-length form, so a binary under a deep
    installation (a uv cache in a long folder) loads past the 260-character path limit."""
    version = _installed_version("duckdb")
    for name in ("sqlite_scanner", "ducklake"):
        path = resources.files(f"duckdb_extension_{name}").joinpath(
            "extensions", f"v{version}", f"{name}.duckdb_extension"
        )
        yield name, loadable(str(path)).replace("'", "''")


def loadable(path: str, *, windows: bool = os.name == "nt") -> str:
    """A binary's path as the engine's loader reads it: forward slashes, or on Windows the
    absolute path behind the extended-length prefix, which lifts the 260-character limit."""
    if not windows:
        return path.replace("\\", "/")
    full = ntpath.abspath(path)
    if full.startswith("\\\\?\\"):
        return full
    return "\\\\?\\UNC\\" + full[2:] if full.startswith("\\\\") else "\\\\?\\" + full


@cache
def _installed_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "absent"


def recorded_environment(packages: Iterable[str] = ()) -> dict[str, object]:
    """The interpreter, the platform and the named packages, as a result records them."""
    return {
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "architecture": platform.machine(),
        "byte_order": sys.byteorder,
        "packages": dict(package_versions(packages)),
    }


__all__ = [
    "FILE_TRUST_SWITCH",
    "OFFLINE_SWITCH",
    "THREAD_SHARE",
    "duckdb_thread_config",
    "file_trust",
    "held_offline",
    "numerical_thread_counts",
    "numerical_thread_limit",
    "numerical_thread_pools",
    "offline",
    "package_versions",
    "python_series",
    "recorded_environment",
    "running_held_offline",
    "set_duckdb_pool_width",
    "thread_share",
]
