"""One process environment snapshot and the declarations that can change its settings."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from types import MappingProxyType
from typing import Protocol, overload

from .agent_hosts import AGENT_HOSTS
from .data_paths import DATA_ROOT_ENV as DATA_ROOT_ENV
from .data_paths import default_data_root

CPU_SHARE = "OMP_NUM_THREADS"
NETWORK_DISABLED = "ALPHALATTICE_NETWORK_DISABLED"
HOST_RESIDENT_ENV = "ALPHALATTICE_HOST_RESIDENT"
RETENTION_DAYS = "ALPHALATTICE_RETENTION_DAYS"
FILE_SCRUB_DAYS = "ALPHALATTICE_FILE_SCRUB_DAYS"
PROCESS_MEMORY_MODE = "ALPHALATTICE_PROCESS_MEMORY_MODE"
BACKUP_ROOT_ENV = "ALPHALATTICE_BACKUP_ROOT"
"""Names the folder every workspace's backup root is a child of; unset, the application data's."""
ROOTS_EXPLICIT_ENV = "ALPHALATTICE_ROOTS_EXPLICIT"
"""Set to 1, every root must be named by its variable: no reader falls back to a default folder."""

_PUBLIC_NAMES = frozenset(
    {
        CPU_SHARE,
        FILE_SCRUB_DAYS,
        HOST_RESIDENT_ENV,
        NETWORK_DISABLED,
        PROCESS_MEMORY_MODE,
        RETENTION_DAYS,
        ROOTS_EXPLICIT_ENV,
        BACKUP_ROOT_ENV,
        "ALPHALATTICE_CACHE_ROOT",
        "ALPHALATTICE_DATA_ROOT",
        "ALPHALATTICE_FILE_TRUST",
        "ALPHALATTICE_LAUNCH",
        "ALPHALATTICE_MODEL_STORE",
        "ALPHALATTICE_SCRIPT_WORKSPACE",
        "ALPHALATTICE_SHELL",
        "ALPHALATTICE_TERMINAL_PANEL_HOST",
        "ALPHALATTICE_WORK_CENSUS",
        "BAGGAGE",
        *(host.session_variable for host in AGENT_HOSTS.values()),
        *(host.home_variable for host in AGENT_HOSTS.values() if host.home_variable),
        "HOME",
        "LOCALAPPDATA",
        "MSYSTEM",
        "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT",
        "PATH",
        "PROGRAMDATA",
        "PWD",
        "SEC_USER_AGENT",
        "TRACEPARENT",
        "UV",
        "USERPROFILE",
        "UV_CACHE_DIR",
        "UV_RUN_RECURSION_DEPTH",
        "UV_TOOL_BIN_DIR",
        "VIRTUAL_ENV",
        "XDG_BIN_HOME",
        "XDG_CACHE_HOME",
        "XDG_DATA_HOME",
    }
)


def _count(value: str) -> int | None:
    value = value.strip()
    if value.isdecimal() and (number := int(value)) > 0:
        return number
    return None


@dataclass(frozen=True)
class Settings:
    """The operator's typed process policy. Unset limits leave their owner's default in force."""

    cpu_cores: int | None
    retention_days: int | None
    network_disabled: bool
    file_scrub_days: int = 7
    process_memory_mode: str = "enforce"

    @classmethod
    def from_values(cls, values: Mapping[str, str]) -> Settings:
        """Project the operator's settings from an admitted environment snapshot."""
        process_memory_mode = values.get(PROCESS_MEMORY_MODE, "enforce")
        if process_memory_mode not in {"observe", "enforce"}:
            raise ValueError("spawn.memory_mode_invalid: use observe or enforce")
        return cls(
            cpu_cores=_count(values.get(CPU_SHARE, "")),
            retention_days=_count(values.get(RETENTION_DAYS, "")),
            network_disabled=values.get(NETWORK_DISABLED) == "1",
            file_scrub_days=_count(values.get(FILE_SCRUB_DAYS, "")) or 7,
            process_memory_mode=process_memory_mode,
        )


@dataclass(frozen=True, repr=False)
class Secret:
    """A process secret that formats as redacted in diagnostics."""

    _value: str

    def reveal(self) -> str:
        """Give the secret to the consumer authorized to use it."""
        return self._value

    def __repr__(self) -> str:
        """Keep the value out of diagnostics."""
        return "<redacted>"

    __str__ = __repr__


class ConfigPort(Protocol):
    """The kernel port for typed policy, public values and protected settings."""

    @property
    def settings(self) -> Settings:
        """The operator's typed policy."""
        ...

    def get(self, name: str, default: str | None = None) -> str | None:
        """Read an ordinary setting."""
        ...

    def secret(self, name: str) -> Secret | None:
        """Read a protected value in its diagnostic-safe form."""
        ...


@dataclass(frozen=True)
class Change:
    """Declare which environment values a trusted caller changes or clears."""

    kind: str
    values: Mapping[str, str | None] = field(repr=False)
    by_default: bool = False
    """Whether the program chose the values, where the person named none."""


@dataclass(frozen=True)
class ConfigEvent:
    """The declaration a consumer can record without retaining any values."""

    kind: str
    names: tuple[str, ...]


class _ChildEnvironment(dict[str, str]):
    """Raw values for process transport with a redacted diagnostic representation."""

    def __repr__(self) -> str:
        return "<private child environment>"

    __str__ = __repr__


@dataclass(frozen=True)
class Config:
    """A sealed process view. Public reads and diagnostic representation omit secrets."""

    _values: Mapping[str, str] = field(repr=False)
    public: Mapping[str, str] = field(init=False, repr=False)
    settings: Settings = field(init=False)
    event: ConfigEvent | None = None
    defaults: frozenset[str] = frozenset()
    """The names whose value the program chose itself (`Change.by_default`)."""

    def __post_init__(self) -> None:
        """Hold independent raw values and their public projection."""
        raw = dict(self._values)
        public = {key: value for key, value in raw.items() if key.upper() in _PUBLIC_NAMES}
        object.__setattr__(self, "_values", MappingProxyType(raw))
        object.__setattr__(self, "public", MappingProxyType(public))
        object.__setattr__(self, "settings", Settings.from_values(public))

    @classmethod
    def capture(cls, read: Callable[[], Mapping[str, str]]) -> Config:
        """Call the startup reader once and hold an independent snapshot."""
        return cls(read())

    @overload
    def get(self, name: str, default: str) -> str: ...

    @overload
    def get(self, name: str, default: None = None) -> str | None: ...

    def get(self, name: str, default: str | None = None) -> str | None:
        """Read one ordinary setting. Protected names are served by `secret`."""
        return self.public.get(name, default)

    def secret(self, name: str) -> Secret | None:
        """Return the protected value in a type safe to format or log."""
        value = self._values.get(name)
        return Secret(value) if value is not None and name.upper() not in _PUBLIC_NAMES else None

    def child_environment(self) -> dict[str, str]:
        """Make the private transport payload for an authorized child process."""
        return _ChildEnvironment(self._values)

    def apply(self, change: Change) -> Config:
        """Make a new view from a declaration without rereading the process environment."""
        values = dict(self._values)
        for name, value in change.values.items():
            if value is None:
                values.pop(name, None)
            else:
                values[name] = value
        changed = frozenset(change.values)
        return Config(
            values,
            event=ConfigEvent(change.kind, tuple(sorted(changed))),
            defaults=self.defaults | changed if change.by_default else self.defaults - changed,
        )

    def named(self, name: str) -> bool:
        """Whether the person, or whoever started this process, gave this setting its value."""
        return name in self.public and name not in self.defaults


_scoped: ContextVar[Config | None] = ContextVar("alphalattice_config")
_startup_lock = Lock()
_startup: Config | None = None


def current() -> Config:
    """The process's startup snapshot or the calling scope's declared view."""
    scope = _scoped.get(None)
    if scope is not None:
        return scope
    global _startup
    if _startup is not None:
        return _startup
    with _startup_lock:
        return _start()


class RootRefusedError(RuntimeError):
    """A root `ALPHALATTICE_ROOTS_EXPLICIT=1` refuses: its `failure_code` names the variable, and
    `fields` what a refusal may carry, so no refusal built from it names a default folder."""

    def __init__(self, code: str, name: str, words: str, value: str | None = None) -> None:
        """Refuse the root variable `name`, with the value it holds when it holds one."""
        self.name, self.value = name, value
        self.failure_code = f"{code}:{name}"
        super().__init__(f"{code}: {words}")

    def fields(self) -> dict[str, str]:
        """The variable refused, and the value it names when it names one."""
        return {"variable": self.name} | ({"value": self.value} if self.value is not None else {})


class RootUnpinnedError(RootRefusedError):
    """A root's variable is unset while `ALPHALATTICE_ROOTS_EXPLICIT=1` forbids its default."""

    def __init__(self, name: str) -> None:
        """Refuse the unset root variable `name`."""
        super().__init__(
            "config.root_unpinned",
            name,
            f"{name} is unset and {ROOTS_EXPLICIT_ENV}=1 forbids its default folder; set {name} "
            "to the folder this process may use.",
        )


class RootUnresolvableError(RootRefusedError):
    """A root's variable names a folder that cannot be resolved while roots must be explicit."""

    def __init__(self, name: str, value: str) -> None:
        """Refuse the root variable `name`, whose value `value` names no readable folder."""
        super().__init__(
            "config.root_unresolvable",
            name,
            f"{name} names {value}, which is missing, a link loop or unreadable, and "
            f"{ROOTS_EXPLICIT_ENV}=1 forbids any other folder; set {name} to a folder this process "
            "can read.",
            value,
        )


_RESOLVED: set[tuple[str, str]] = set()
"""Each (variable, value) already resolved to a readable folder, so a reader checks it once."""


def roots_explicit() -> bool:
    """Whether `ALPHALATTICE_ROOTS_EXPLICIT=1`: every root is named, and no default folder used."""
    return current().get(ROOTS_EXPLICIT_ENV, "").strip() == "1"


def pinned_root(name: str) -> Path | None:
    """The folder the root variable `name` names; unset, None, so the reader uses its default.

    With `ALPHALATTICE_ROOTS_EXPLICIT=1` an unset root is refused by name, and so is a named one
    that is missing, a link loop or unreadable: a process that must never write the person's own
    folders fails at its first read of a root it cannot use, never falling back."""
    named = current().get(name, "").strip()
    if not roots_explicit():
        return Path(named) if named else None
    if not named:
        raise RootUnpinnedError(name)
    if (name, named) not in _RESOLVED:
        try:
            with os.scandir(Path(named).resolve(strict=True)):
                pass
        except (OSError, RuntimeError) as error:  # RuntimeError: a link loop before Python 3.13
            raise RootUnresolvableError(name, named) from error
        _RESOLVED.add((name, named))
    return Path(named)


def data_root() -> Path:
    """The process's data root: `ALPHALATTICE_DATA_ROOT`, else the application data folder.

    It is read here, with the standard library alone, so the console's thin path can find the
    data root's Host (kernel.data_layer.root re-exports it for the data layer)."""
    return pinned_root(DATA_ROOT_ENV) or users_data_root()


def users_data_root() -> Path:
    """The user's application data folder, which is the data root wherever none was named."""
    return default_data_root(current().public)


CACHE_ROOT_ENV = "ALPHALATTICE_CACHE_ROOT"
"""Names the folder of this user's rebuildable caches; unset, the platform's cache folder."""


def cache_root() -> Path:
    """The user's cache folder, outside every workspace and data root: `ALPHALATTICE_CACHE_ROOT`,
    else `%LOCALAPPDATA%/AlphaLatticeCache` on Windows and `$XDG_CACHE_HOME/alphalattice` (by
    default `~/.cache/alphalattice`) elsewhere. What it holds is rebuilt when missing."""
    if (pinned := pinned_root(CACHE_ROOT_ENV)) is not None:
        return pinned
    values = current()
    if os.name == "nt":
        local = values.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local) / "AlphaLatticeCache"
    cache = values.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(cache) / "alphalattice"


def backup_root() -> Path:
    """The folder every workspace's backup root is a child of: `ALPHALATTICE_BACKUP_ROOT`, else
    `backups` in the application data folder, whatever data root the process serves."""
    if (pinned := pinned_root(BACKUP_ROOT_ENV)) is not None:
        return pinned
    values = current()
    if os.name == "nt":
        local = values.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local) / "AlphaLattice" / "backups"
    data = values.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(data) / "alphalattice" / "backups"


def _start() -> Config:
    """Capture the process environment once with the startup lock held."""
    global _startup
    if _startup is None:
        _startup = Config.capture(lambda: os.environ)
    return _startup


def _apply_process(change: Change, *, native: bool) -> Config:
    """Publish a process declaration with the startup lock held."""
    global _startup
    scope = _scoped.get(None)
    changed = (scope if scope is not None else _start()).apply(change)
    if native:
        _write_native(change)
    if scope is None:
        _startup = changed
    else:
        _scoped.set(changed)
    return changed


def declare(change: Change, *, native: bool = False) -> Config:
    """Apply a declared process change without silently rereading the environment."""
    with _startup_lock:
        return _apply_process(change, native=native)


def _write_native(change: Change) -> None:
    """Write the platform environment read by third-party libraries at import."""
    for name, value in change.values.items():
        if value is None:
            with suppress(KeyError):
                del os.environ[name]
        else:
            os.environ[name] = value


def declare_native_startup(change: Change) -> None:
    """Set native library defaults while preserving the captured operator policy."""
    with _startup_lock:
        _start()
        _write_native(change)


@contextmanager
def native_override(change: Change) -> Iterator[None]:
    """Hold native library variables for a load that reads them at import, then write back
    exactly the values the process's native environment held before."""
    with _startup_lock:
        _start()
        prior = {name: os.environ.get(name) for name in change.values}
        _write_native(change)
    try:
        yield
    finally:
        with _startup_lock:
            _write_native(Change("restore-" + change.kind, prior))


def consume_secret(name: str) -> Secret | None:
    """Take a protected handoff once and remove it from subsequent child environments."""
    with _startup_lock:
        scope = _scoped.get(None)
        held = (scope if scope is not None else _start()).secret(name)
        if held is not None:
            _apply_process(Change("secret-consumed", {name: None}), native=scope is None)
        return held


@contextmanager
def process_override(change: Change, *, native: bool = False) -> Iterator[Config]:
    """Hold a declared change while a process-owned operation borrows its settings."""
    with _startup_lock:
        scope = _scoped.get(None)
        before = scope if scope is not None else _start()
        changed = _apply_process(change, native=native)
    try:
        yield changed
    finally:
        prior = {name: before._values.get(name) for name in change.values}
        restored = Change("restore-" + change.kind, prior, before.defaults >= prior.keys())
        declare(restored, native=native)


@contextmanager
def using(config: Config) -> Iterator[Config]:
    """Bind an explicitly admitted view to a caller, including its nested reads."""
    token = _scoped.set(config)
    try:
        yield config
    finally:
        _scoped.reset(token)


@contextmanager
def override(change: Change) -> Iterator[Config]:
    """Declare a scoped change. Exiting restores the enclosing view."""
    with using(current().apply(change)) as config:
        yield config
