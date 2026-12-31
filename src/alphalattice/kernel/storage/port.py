"""The one port every DuckDB open of this process goes through.

- **The driver** is injected (`install_driver`): the product's (control.workspace_runtime's
  reader_threads) installs itself when it is imported, and each process's entry installs it (the
  CLI and Host entry, each Task worker). The kernel imports only the standard library and opens
  nothing itself: an open with no driver installed is refused by name.
- **Every instance open is counted** by its target (`opens`): a data root's file or ``:memory:``;
  another connection to an instance the process holds open is opened inside `attaching` and not
  counted. A
  workspace file's owner keeps one instance of the file per process for as long as its session
  lives, and threads take cursors from it (control.workspace_runtime.database); this port is
  where that instance, and every other, is opened.
- **The in-memory instance** (`memory`): one per process, opened at its first use, whose cursors
  serve the short in-memory computations that each opened an instance of their own. A cursor is
  its own connection: what one registers, another does not see.
- **Table schemas** (`schema`): read once per data root and table, and kept until the root's
  writer revision changes; the root's owner names the revision.
- **Opens outside the engine** (`outside`): a reader of a file's bytes, or its replacement, names
  the file first, and the owner holding an instance of it (`on_outside`) lets go of what would
  refuse that access or keep the replaced file's old contents, until the block ends.
- **Teardown** (`on_teardown`, `close`): each owner's own, when the process ends or a caller
  closes the sessions, then the in-memory instance.
"""

from __future__ import annotations

import atexit
import os
import sys
import threading
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from errno import EACCES, EAGAIN
from functools import partial
from os import PathLike
from pathlib import Path
from typing import IO, Any, Final, Protocol, cast
from weakref import WeakKeyDictionary, finalize

from alphalattice.kernel.files import retry_held
from alphalattice.kernel.resources import (
    TaskResource,
    active_task_resources,
    register_task_resource,
)

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

HOST_LOCK_NAME: Final = "host.lock"
LOCK_AT: Final = 1 << 30
"""The Windows lease byte is past the holder's readable name at the start of the file."""


MEMORY = ":memory:"
"""The in-memory target, counted as one target however many instances it names."""


class StoragePort(Protocol):
    """The kernel port for persistent storage sessions and objects."""


def host_lease_path(root: Path) -> Path:
    """The exclusive writer lease for the data root."""
    return root / "machine" / HOST_LOCK_NAME


def lock_byte(handle: IO[bytes]) -> None:
    """Take the file's exclusive lease without blocking until the handle closes."""
    if sys.platform == "win32":
        handle.seek(LOCK_AT)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def host_lease_held(root: Path) -> bool:
    """Probe the existing lease without creating its file or changing its holder record."""
    return lease_held(host_lease_path(root))


def lease_held(path: Path) -> bool:
    """Whether another handle has the lease of this file; none has that of one that is not there."""
    try:
        handle = path.open("rb", buffering=0)
    except FileNotFoundError:
        return False
    with handle:
        try:
            lock_byte(handle)
        except OSError as error:
            if error.errno in {EACCES, EAGAIN}:
                return True
            raise
    return False


def hold(path: Path) -> IO[bytes] | None:
    """An exclusive hold on `path`, kept while the returned handle is open; None when another
    handle, in this process or another, holds it, or when the file it locked is no longer the one
    at `path` (`drop` removed it between the open and the lock). The holder's death releases it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    return hold_there(path)


def hold_there(path: Path) -> IO[bytes] | None:
    """`hold` in a folder that stands: it makes none, so it never makes a data root's."""
    handle = path.open("a+b", buffering=0)
    try:
        lock_byte(handle)
        if os.path.samestat(os.fstat(handle.fileno()), os.stat(path)):
            return handle
    except OSError:
        pass  # held by another, or removed after the open: no hold either way
    handle.close()
    return None


def drop(handle: IO[bytes], path: Path) -> None:
    """Give up a hold and remove its file, so no later `hold` takes a file no longer at `path`.

    POSIX removes the file while it is still held. Windows cannot remove an open file, so the
    hold ends first; a handle that opened the file meanwhile keeps it, since the removal fails.
    """
    if sys.platform != "win32":
        path.unlink(missing_ok=True)
        handle.close()
        return
    handle.close()
    try:
        path.unlink(missing_ok=True)
    except PermissionError:
        return  # another handle opened it after the hold ended: the file is that holder's now


def hold_soon(
    path: Path,
    delays: Sequence[float],
    *,
    take: Callable[[Path], IO[bytes] | None] | None = None,
    meanwhile: Callable[[], object] | None = None,
) -> IO[bytes]:
    """The `hold` of a file, or what `take` takes, that another process has only for a moment, asked
    for again after each delay; `meanwhile` is asked first and may refuse by its own name. One that
    outlasts them is `ReplaceBlocked`. A folder that takes no file raises at once, but on Windows,
    where a file that is being removed refuses the same way."""
    got: list[IO[bytes]] = []

    def taken() -> None:
        if (one := (take or hold)(path)) is None:
            if meanwhile is not None:
                meanwhile()
            raise BlockingIOError(EAGAIN, "another process has it", str(path))
        got.append(one)

    again = (BlockingIOError, PermissionError) if os.name == "nt" else (BlockingIOError,)
    retry_held(taken, path, delays=delays, held=lambda error: isinstance(error, again))
    return got[0]


class Driver(Protocol):
    """What opens an engine instance: DuckDB's `connect`, with the product's settings."""

    connection_type: type
    relation_type: type

    def connect(self, target: str, *, read_only: bool, config: Mapping[str, object]) -> Any:
        """Open `target` (a file path or ``:memory:``) in the access mode with `config`."""


_LOCK = threading.Lock()
_DRIVER: list[Driver] = []
_OPENS: Counter[str] = Counter()
_MEMORY: list[Any] = []
"""The process's in-memory instance's root connection, once opened."""
_SCHEMAS: dict[tuple[str, str | tuple[str, str]], tuple[int, object]] = {}
"""Per data root and table: the writer revision a schema was read at, and the schema."""
_TEARDOWNS: list[Callable[[], None]] = []
_OUTSIDE: list[Callable[[tuple[PathLike[str], ...], bool], Callable[[], None]]] = []
"""The owners that hold instances of files: each lets go of what an access outside the engine
needs, and answers the end it calls when the access is over."""
_ATTACHING: ContextVar[bool] = ContextVar("storage_attaching", default=False)
"""Inside `attaching`: an open is another connection to an instance already open."""


class DriverMissing(RuntimeError):
    """An open in a process whose entry installed no driver."""


class TaskRelations:
    """The live relations borrowed from a Task's storage connection."""

    def __init__(self) -> None:
        """Keep only live borrows, so intermediate query expressions can disappear."""
        self._live: WeakKeyDictionary[Any, TaskResource] = WeakKeyDictionary()

    def hold(self, value: Any, opener: tuple[str, int]) -> Any:
        """Enroll a relation without extending the lifetime of temporary query results."""
        return _TaskRelation(value, self, opener) if active_task_resources() else value

    def track(self, holder: Any, value: Any, opener: tuple[str, int]) -> TaskResource | None:
        """Enroll a borrow that an existing connection wrapper already represents."""
        resource = register_task_resource("relation", value.close, opener=opener)
        if resource is not None:
            self._live[holder] = resource
            finalize(holder, resource.release)
        return resource

    def close(self) -> None:
        """Close surviving relations before their connection returns."""
        for resource in reversed(tuple(self._live.values())):
            resource.close()


class _TaskRelation:
    def __init__(self, value: Any, owner: TaskRelations, opener: tuple[str, int]) -> None:
        resource = owner.track(self, value, opener)
        assert resource is not None
        self._value, self._resource, self._owner = value, resource, owner

    def close(self) -> None:
        """Finish this relation's result and return the borrow."""
        self._resource.close()

    def __repr__(self) -> str:
        self._resource.check_owner()
        return repr(self._value)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        self._resource.check_owner()
        value = getattr(self._value, name)
        return partial(self._call, value) if callable(value) else value

    def _call(self, method: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        self._resource.check_owner()
        result = method(
            *(raw_relation(value) for value in args),
            **{name: raw_relation(value) for name, value in kwargs.items()},
        )
        if result is self._value:
            return self
        if isinstance(result, type(self._value)):
            caller = sys._getframe(1)
            return self._owner.hold(result, (caller.f_code.co_filename, caller.f_lineno))
        return result


def raw_relation(value: Any) -> Any:
    """Resolve a borrowed relation only for an engine call in its owning Task."""
    if isinstance(value, _TaskRelation):
        value._resource.check_owner()
        return value._value
    return value


class _TaskConnection:
    def __init__(self, connection: Any, driver: Driver) -> None:
        self._value, self._driver = connection, driver
        self._relations = TaskRelations()
        self._resource: TaskResource | None = None

    def close(self) -> None:
        """Return surviving relations and then close the engine connection."""
        try:
            self._relations.close()
        finally:
            self._value.close()
        if self._resource is not None:
            self._resource.release()

    def __enter__(self) -> _TaskConnection:
        self._check_owner()
        return self

    def __exit__(self, *_error: object) -> None:
        self.close()

    def _check_owner(self) -> None:
        if self._resource is not None:
            self._resource.check_owner()

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        self._check_owner()
        value = getattr(self._value, name)
        return partial(self._call, value) if callable(value) else value

    def _call(self, method: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        self._check_owner()
        result = method(
            *(raw_relation(value) for value in args),
            **{name: raw_relation(value) for name, value in kwargs.items()},
        )
        if result is self._value:
            return self
        if isinstance(result, self._driver.relation_type):
            caller = sys._getframe(1)
            return self._relations.hold(result, (caller.f_code.co_filename, caller.f_lineno))
        if isinstance(result, self._driver.connection_type):
            caller = sys._getframe(1)
            return _task_connection(
                result, self._driver, "cursor", (caller.f_code.co_filename, caller.f_lineno)
            )
        return result


def _task_connection(
    value: Any, driver: Driver, kind: str, opener: tuple[str, int]
) -> _TaskConnection:
    connection = _TaskConnection(value, driver)
    connection._resource = register_task_resource(kind, connection.close, opener=opener)
    return connection


def install_driver(driver: Driver | None) -> Driver | None:
    """Serve every later open through `driver` (None: no driver, so the next open is refused);
    the driver it replaces comes back."""
    with _LOCK:
        previous = _DRIVER[0] if _DRIVER else None
        _DRIVER[:] = [] if driver is None else [driver]
    return previous


def _driver() -> Driver:
    with _LOCK:
        if _DRIVER:
            return _DRIVER[0]
    raise DriverMissing(
        "storage.driver_missing: no DuckDB driver is installed in this process; its entry "
        "installs the product's (alphalattice.control.workspace_runtime.reader_threads.DRIVER)"
    )


def connect(
    target: str,
    *,
    read_only: bool = False,
    config: Mapping[str, object] | None = None,
    owner_lifetime: bool = False,
) -> Any:
    """Open an engine instance of `target` through the driver, counted by its target unless it
    is another connection to an instance already open (`attaching`)."""
    driver = _driver()
    if not _ATTACHING.get():
        with _LOCK:
            _OPENS[target] += 1
    value = driver.connect(target, read_only=read_only, config=dict(config or {}))
    if owner_lifetime or not active_task_resources():
        return value
    caller = sys._getframe(1)
    return _task_connection(
        value, driver, "connection", (caller.f_code.co_filename, caller.f_lineno)
    )


def cursor(owner: Any, *, owner_lifetime: bool = False) -> Any:
    """Borrow an independent cursor and enroll it in the current Task."""
    value = owner.cursor()
    if owner_lifetime or not active_task_resources():
        return value
    driver = _driver()
    if not isinstance(value, driver.connection_type):
        return value  # the workspace or task connection already owns it
    caller = sys._getframe(1)
    return _task_connection(value, driver, "cursor", (caller.f_code.co_filename, caller.f_lineno))


@contextmanager
def attaching() -> Iterator[None]:
    """Opens in this block are further connections to an instance this process holds open: the
    engine attaches them to it, and they are not counted as instances."""
    token = _ATTACHING.set(True)
    try:
        yield
    finally:
        _ATTACHING.reset(token)


def opens() -> dict[str, int]:
    """The instances this process has opened so far, by target."""
    with _LOCK:
        return dict(_OPENS)


@contextmanager
def memory(config: Mapping[str, object] | None = None) -> Iterator[Any]:
    """A cursor of the process's in-memory instance, closed when the block ends. The instance is
    opened at the first use with `config`, which every later use shares."""
    with _LOCK:
        root = _MEMORY[0] if _MEMORY else None
    if root is None:
        opened = connect(MEMORY, config=config, owner_lifetime=True)
        with _LOCK:
            if not _MEMORY:
                _MEMORY.append(opened)
                opened = None
            root = _MEMORY[0]
        if opened is not None:  # another thread opened it first
            opened.close()
    with _LOCK:
        borrowed = root.cursor()
    if active_task_resources():
        caller = sys._getframe(2)  # through contextlib to the with statement
        borrowed = _task_connection(
            borrowed, _driver(), "cursor", (caller.f_code.co_filename, caller.f_lineno)
        )
    try:
        yield borrowed
    finally:
        borrowed.close()


def first(result: Any) -> Any:
    """Read one row from DuckDB and finish the statement before returning."""
    row = result.fetchone()
    result.complete()
    return row


def schema[T](
    root: str,
    table: str | tuple[str, str],
    revision: int,
    read: Callable[[], T],
    *,
    installed_revision: Callable[[], int] | None = None,
    recheck: Callable[[T], T] | None = None,
) -> T:
    """Keep the schema at the revision its owner names.

    An installer uses the committed revision after its writes and can recheck the last
    installed shape after an unrelated DDL. Failed checks leave no new entry.
    """
    key = (root, table)
    with _LOCK:
        held = _SCHEMAS.get(key)
    if held is not None and held[0] == revision:
        return cast(T, held[1])
    value = recheck(cast(T, held[1])) if held is not None and recheck is not None else read()
    if installed_revision is not None:
        revision = installed_revision()
    with _LOCK:
        _SCHEMAS[key] = (revision, value)
    return value


def on_outside(
    callback: Callable[[tuple[PathLike[str], ...], bool], Callable[[], None]],
) -> None:
    """Call `callback(paths, replacing)` before each access to `paths` outside the engine
    (`outside`), each owner's once; the end it returns runs when the access is over."""
    with _LOCK:
        if callback not in _OUTSIDE:
            _OUTSIDE.append(callback)


@contextmanager
def outside(*paths: PathLike[str], replacing: bool = False) -> Iterator[None]:
    """A block that reads `paths`' bytes, or replaces them (`replacing`), outside the engine:
    each owner holding an instance of one lets go of what would refuse the access, or would keep
    serving a replaced file's old contents, and keeps none of it until the block ends."""
    with _LOCK:
        owners = list(_OUTSIDE)
    with ExitStack() as ends:
        for owner in owners:
            ends.callback(owner(paths, replacing))
        yield


def on_teardown(callback: Callable[[], None]) -> None:
    """Run `callback` when the sessions close (`close`), each owner's once."""
    with _LOCK:
        if callback not in _TEARDOWNS:
            _TEARDOWNS.append(callback)


def close() -> None:
    """Close the sessions: each owner's teardown, then the in-memory instance. Every teardown
    runs; the first failure is raised after them."""
    with _LOCK:
        teardowns = list(_TEARDOWNS)
        root = _MEMORY.pop() if _MEMORY else None
        _SCHEMAS.clear()
    failure: BaseException | None = None
    for teardown in teardowns:
        try:
            teardown()
        except BaseException as error:  # every owner's teardown runs; the first is raised
            failure = failure or error
    if root is not None:
        root.close()
    if failure is not None:
        raise failure


atexit.register(close)
