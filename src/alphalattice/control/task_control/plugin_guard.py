"""The guarded child a user's or an agent's plugin runs in (`python -I -B -m` this module).

Its parent (`plugin_child.GuardedPlugin`) writes one JSON-RPC request to its standard input: the
plugin's entry and verified source bytes, its parameters, its staging folder and its lease. The
child answers once on its standard output, which it first moves aside so the plugin's own prints
go to its error stream. Data stays in files: the plugin reads the read-only data root and writes
Parquet beside its answer in the staging folder.

Before the plugin's code loads, the child confines itself with what its system offers without
administrator rights, then installs a Python audit hook (PEP 578). On Windows it labels its staging
folder Low and lowers its own token to Low integrity, so the system refuses a write anywhere else;
its parent's Job holds one process. On Linux, Landlock confines writes to the staging folder (and
TCP from kernel 6.7) where the kernel has it, and the parent's cgroup scope holds memory. Every
POSIX system bounds its CPU seconds and open files; on macOS those limits, the hook, the
redirected folders, the parent's process group and its polled resident memory are all there is.

The hook refuses, by name and by CPython's own audit event names: a network connect or lookup,
unless the lease grants network; a subprocess or a fork; and a write, rename or delete of a path
that does not resolve inside the staging folder, each path placed by its own directory
descriptor, a link counting as outside. The child's first finder refuses every module, a
submodule included, whose resolved origin lies outside the environment the child started with
and the plugin's own sources; the hook refuses any import once that finder is no longer first.
Every other event passes: it stops a wrong plugin, not a hostile one. A refusal is recorded even
when the plugin catches it, and the answer then names the first. The plugin starts only once the
hook has heard the child's probe event, so a registration an earlier hook refused, loudly or
silently, refuses the start. In a run its parent will cancel (`hold`), the child sends
`STARTED_NOTICE` on its answer stream once its hook has heard that probe, so its parent's started
signal comes from this guarded interpreter and never from a launch bootstrap; it then runs the
plugin and holds, alive, reading its request stream until its parent closes it once its owner
has answered that signal, the release, or until the cancel ends its tree or its lease's timeout
ends it.

A slice too large for its request comes as one Parquet file (`slice`), one row whose columns are
the slice's parameters in their JSON shape (`plugin_staging.write_slice`). The child reads that
row into the same parameters once its hook is installed and its system facts held
(`hold_system_facts`), and before the plugin's own sources can be found, so the plugin is given
the same parameters however its slice came and none of its modules reaches that read.

A data source's child (`source`) has no network either: its `get` is a line to its parent, which
fetches and names the file it wrote the body in (`source_run`), and its rows come back as a file.

A library's child is this file run by the library's own Python, which has none of our packages: the
module imports the standard library alone, and what `serve` needs of ours it loads itself. It calls
what it is told of the library (`library`) and writes the answer to a file. Its sockets reach the
run's gate and nothing else. Native code is not Python's to hold: a library's own that ignores its
proxy setting goes where it likes.
"""

from __future__ import annotations

import base64
import ctypes
import errno
import importlib.abc
import importlib.machinery
import importlib.util
import json
import math
import os
import platform
import signal
import site
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import FrameType, ModuleType
from typing import Any

HOME = ".plugin-home"
"""The folder in the staging folder that the child's working directory and home point into; its
parent removes it before the staged files are checked."""

STARTED_NOTICE = '{"jsonrpc": "2.0", "method": "plugin.started"}'
"""The JSON-RPC notification a held child sends on its answer stream, before its one response,
once its hook has heard its probe: its started signal, read by its parent."""

LOOPBACK = "127.0.0.1"

REDIRECTED = ("HOME", "USERPROFILE", "TMP", "TEMP", "TMPDIR", "XDG_CACHE_HOME")

NETWORK = frozenset(
    {
        "socket.connect",
        "socket.getaddrinfo",
        "socket.gethostbyname",
        "socket.gethostbyaddr",
        "socket.getnameinfo",
    }
)
SUBPROCESS = frozenset(
    {"subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.posix_spawn"}
    | {"os.fork", "os.forkpty"}  # os.spawn* forks on POSIX, raising os.fork, not os.spawn
)
WRITES: Mapping[str, tuple[tuple[int, int | None], ...]] = {
    # event: each path's argument position and the position of its own dir_fd
    "open": ((0, None),),
    "os.rename": ((0, 2), (1, 3)),  # os.replace raises it too
    "os.remove": ((0, 1),),  # os.unlink raises it too
    "os.rmdir": ((0, 1),),
    "os.mkdir": ((0, 2),),
    "shutil.rmtree": ((0, 1),),
}
PROBE = "alphalattice.plugin_guard.probe"
"""The event the child raises once its hook is added, so a registration an earlier hook
suppressed is caught before the plugin loads."""
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC


class Refused(Exception):
    """A guarded run the child does not finish, by its registered code."""

    def __init__(self, code: str, detail: str, refusals: Sequence[Mapping[str, str]] = ()) -> None:
        """Name the refusal, what met it and every refusal the hook recorded."""
        super().__init__(f"{code}: {detail}")
        self.code, self.detail, self.refusals = code, detail, tuple(refusals)


if __package__:
    from alphalattice.kernel.files import path_spelling, resolved_path
else:
    # The library interpreter runs this file with an isolated import path. Load the
    # same standard-library module by its installed location before guarding imports.
    _path_file = Path(__file__).parents[2] / "kernel" / "files" / "paths.py"
    _path_spec = importlib.util.spec_from_file_location("_alphalattice_paths", _path_file)
    assert _path_spec is not None and _path_spec.loader is not None
    _paths = importlib.util.module_from_spec(_path_spec)
    _path_spec.loader.exec_module(_paths)
    path_spelling = _paths.path_spelling
    resolved_path = _paths.resolved_path


def leads_to(path: str) -> str:
    """Follow links and use the platform's casing for the audit hook's comparisons."""
    return os.path.normcase(resolved_path(path))


class Guard:
    """Classify one audit event against a staging folder, a lease and the environment's
    folders."""

    def __init__(
        self,
        staging: str,
        *,
        network: bool,
        environment: frozenset[str],
        gate: int | None = None,
    ) -> None:
        """Bind the real staging folder, whether the lease grants network, the environment's
        folders (`environment_folders`) and, for a library's child, its gate's port."""
        self.root = leads_to(staging)
        self._network, self._gate = network, gate
        # Each folder by the name it was given and by the one it leads to: an installer's Python
        # stands behind a link, which a busy machine may fail to follow for a moment.
        given = {os.path.normcase(os.path.abspath(root)) for root in environment}
        self._roots = frozenset(given | {leads_to(root) for root in environment})
        self._busy = threading.local()
        self.finder: object = None
        self.active = False
        self.refusals: list[dict[str, str]] = []

    def refusal(self, event: str, args: tuple[Any, ...]) -> tuple[str, str] | None:
        """The registered code and the detail for an event the guard refuses, else None."""
        if event in NETWORK:
            if self._network or (self._gate is not None and _to_gate(event, args, self._gate)):
                return None
            return "task_control.plugin_network_refused", event
        if event in SUBPROCESS:
            return "task_control.plugin_subprocess_refused", event
        if event == "import" and self.finder is not None and sys.meta_path[:1] != [self.finder]:
            return "task_control.plugin_import_outside_environment", "the import system changed"
        if event in WRITES:
            if event == "open" and not _writes(args):
                return None
            for position, descriptor in WRITES[event]:
                directory = None if descriptor is None else args[descriptor]
                if not self._inside(args[position], directory):
                    return "task_control.plugin_write_outside_staging", f"{event} {args[position]}"
        return None

    def module_refusal(
        self, name: str, spec: importlib.machinery.ModuleSpec | None
    ) -> tuple[str, str] | None:
        """Refuse a module whose spec would load it from outside the environment, every spec
        judged by its own origin on every resolution, a submodule's included, never by a name
        approved before; one found nowhere is left to fail as Python fails it, so an optional
        import a library tries is no refusal. The plugin's own modules never reach it: the
        child's first finder serves them."""
        if spec is None:
            return None
        if spec.origin is None or spec.origin in ("built-in", "frozen"):
            places = list(spec.submodule_search_locations or ())
        else:
            places = [spec.origin]
        if all(self._held(place) for place in places):
            return None
        return "task_control.plugin_import_outside_environment", name

    def record(self, code: str, event: str, detail: str) -> None:
        """Keep a refusal, even one the plugin goes on to catch."""
        if len(self.refusals) < 32:
            self.refusals.append({"code": code, "event": event, "detail": detail})

    def __call__(self, event: str, args: tuple[Any, ...]) -> None:
        """The audit hook: record and raise a refusal; re-entered events pass."""
        if event == PROBE:
            self.active = True
            return
        if getattr(self._busy, "active", False):
            return
        self._busy.active = True
        try:
            found = self.refusal(event, args)
        finally:
            self._busy.active = False
        if found is not None:
            code, detail = found
            self.record(code, event, detail)
            # an import is refused as one that finds nothing would be; the record names it
            refusal = ModuleNotFoundError if event == "import" else PermissionError
            raise refusal(f"{code}: {detail}")

    def _inside(self, path: object, directory: object) -> bool:
        if isinstance(path, int):
            return True  # a descriptor already open; its opening was checked
        if not isinstance(path, str | bytes | os.PathLike):
            return False
        text = os.fsdecode(path)
        if directory not in (None, -1) and not os.path.isabs(text):
            return False  # relative to a directory descriptor the guard cannot place
        absolute = os.path.abspath(text)
        real = leads_to(absolute)
        named = os.path.normcase(path_spelling(Path(absolute)))
        return real == named and (real == self.root or real.startswith(self.root + os.sep))

    def _held(self, place: str) -> bool:
        real = leads_to(place)
        return any(real.startswith(root + os.sep) for root in self._roots)


_PAIR = (os.path.join(os.path.dirname(os.__file__), "socket.py"), "_fallback_socketpair")
"""What makes a pair of sockets where the system has none."""


def _to_gate(event: str, args: tuple[Any, ...], port: int) -> bool:
    """Whether a network event stays on this machine and, where it connects, goes to the gate, or
    is an event loop's pair of sockets, which Windows makes by connecting one to the other."""
    if event != "socket.connect":
        return args[0] in (None, "localhost", LOOPBACK)
    frame: FrameType | None = sys._getframe()
    while frame is not None and frame.f_code.co_filename == __file__:
        frame = frame.f_back
    if frame is not None and (frame.f_code.co_filename, frame.f_code.co_name) == _PAIR:
        return True
    return isinstance(args[1], tuple) and args[1][:2] == (LOOPBACK, port)


def environment_folders() -> frozenset[str]:
    """The folders the interpreter loads from now, the environment a guarded plugin imports
    from: its import path and each loaded top-level module's folder, an editable install's
    among them."""
    places = [entry for entry in sys.path if entry]
    for name, module in list(sys.modules.items()):
        file = getattr(module, "__file__", None)
        if "." not in name and isinstance(file, str):
            folder = os.path.dirname(file)
            places.append(os.path.dirname(folder) if hasattr(module, "__path__") else folder)
    return frozenset(places)


def _writes(args: tuple[Any, ...]) -> bool:
    _, mode, flags = args
    if isinstance(mode, str) and any(sign in mode for sign in "wax+"):
        return True
    return isinstance(flags, int) and bool(flags & _WRITE_FLAGS)


class Sources(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """The child's first finder: it serves the plugin's verified source bytes as its modules,
    never re-reading its folder, and finds every other module through the finders after it,
    refusing by name one the guard finds would load from outside the environment."""

    def __init__(self, sources: Mapping[str, bytes]) -> None:
        """Name each source as the module its path is; its guard is bound once installed."""
        self.guard: Guard | None = None
        self._modules: dict[str, tuple[str, bytes, bool]] = {}
        for relative, body in sources.items():
            if not relative.endswith(".py"):
                continue
            parts = relative[:-3].split("/")
            package = parts[-1] == "__init__"
            name = ".".join(parts[:-1] if package else parts)
            self._modules[name] = (relative, body, package)

    def find_spec(
        self, fullname: str, path: object = None, target: object = None
    ) -> importlib.machinery.ModuleSpec | None:
        """Find the plugin's own module first, then ask the finders after it and the guard."""
        if fullname in self._modules:
            relative, _, package = self._modules[fullname]
            return importlib.util.spec_from_loader(
                fullname, self, origin=f"plugin:{relative}", is_package=package
            )
        spec = None
        for finder in sys.meta_path[sys.meta_path.index(self) + 1 :]:
            find = getattr(finder, "find_spec", None)
            spec = None if find is None else find(fullname, path, target)
            if spec is not None:
                break
        if self.guard is not None and (found := self.guard.module_refusal(fullname, spec)):
            code, detail = found
            self.guard.record(code, "import", detail)
            raise ModuleNotFoundError(f"{code}: {detail}")
        return spec

    def create_module(self, spec: importlib.machinery.ModuleSpec) -> None:
        """Let Python make the module as it makes any other."""
        return None

    def exec_module(self, module: ModuleType) -> None:
        """Run the verified bytes as the module, under a name its tracebacks show."""
        relative, body, package = self._modules[module.__name__]
        if package:
            module.__path__ = []
        exec(compile(body, f"plugin:{relative}", "exec"), module.__dict__)


def confine(staging: str, lease: Mapping[str, Any]) -> str:
    """Set this system's confinement for the child before the plugin loads; the layer set."""
    try:
        if sys.platform == "win32":
            _enter_home(staging)
            _drop_file_privileges()
            label_low(staging)
            _lower_to_low_integrity()
            return "low-integrity"
        _bound(lease)
        if sys.platform == "linux":
            return "landlock" if _landlock(staging, network=bool(lease["network"])) else "rlimits"
        return "rlimits"
    except OSError as error:
        raise Refused("task_control.plugin_confinement_failed", str(error)) from error


UNENTERED = "task_control.plugin_staging_unentered"


def _enter_home(staging: str) -> None:
    """Enter the child's home in its staging folder, which its Host could not start it in on
    Windows (`plugin_child._child`), before any plugin code loads; a home it cannot enter, as a
    long path on a host without long-path support, refuses by name."""
    home = os.path.join(staging, HOME)
    try:
        os.chdir(home)
    except OSError as error:
        raise Refused(UNENTERED, f"{home} cannot be entered: {error}") from error


def _bound(lease: Mapping[str, Any]) -> None:
    if sys.platform == "win32":
        return
    import resource  # lazy: POSIX only

    seconds = math.ceil(lease["timeout_ms"] / 1000 * lease["threads"]) + 1
    for limit, value in ((resource.RLIMIT_CPU, seconds), (resource.RLIMIT_NOFILE, 1024)):
        _, hard = resource.getrlimit(limit)
        value = value if hard == resource.RLIM_INFINITY else min(value, hard)
        resource.setrlimit(limit, (value, value))


def _landlock(staging: str, *, network: bool) -> bool:
    """Confine this process's writes to `staging`, and its TCP unless the lease grants network;
    False where the kernel offers no Landlock."""
    if sys.platform != "linux":
        return False

    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    create, add_rule, restrict = 444, 445, 446  # the generic syscall table's numbers
    abi = libc.syscall(ctypes.c_long(create), None, ctypes.c_size_t(0), ctypes.c_uint32(1))
    if abi < 0:
        if ctypes.get_errno() in (errno.ENOSYS, errno.EOPNOTSUPP):
            return False
        raise OSError(ctypes.get_errno(), "landlock version unreadable")
    writes = sum(1 << bit for bit in (1, 4, 5, 6, 7, 8, 9, 10, 11, 12))  # write, remove, make
    writes |= (1 << 13 if abi >= 2 else 0) | (1 << 14 if abi >= 3 else 0)  # refer, truncate

    class Ruleset(ctypes.Structure):
        _fields_ = [("fs", ctypes.c_uint64), ("net", ctypes.c_uint64)]

    class Beneath(ctypes.Structure):
        _pack_ = 1
        _fields_ = [("allowed", ctypes.c_uint64), ("parent", ctypes.c_int32)]

    ruleset = Ruleset(writes, 0 if network or abi < 4 else 0b11)  # bind and connect TCP
    size = ctypes.sizeof(ruleset) if abi >= 4 else 8
    handle = libc.syscall(ctypes.c_long(create), ctypes.byref(ruleset), ctypes.c_size_t(size), 0)
    if handle < 0:
        raise OSError(ctypes.get_errno(), "landlock ruleset refused")
    parent = os.open(staging, os.O_PATH | os.O_CLOEXEC)
    try:
        rule = Beneath(writes, parent)
        if libc.syscall(ctypes.c_long(add_rule), handle, 1, ctypes.byref(rule), 0) < 0:
            raise OSError(ctypes.get_errno(), "landlock rule refused")
        if libc.prctl(38, 1, 0, 0, 0) < 0:  # PR_SET_NO_NEW_PRIVS
            raise OSError(ctypes.get_errno(), "no_new_privs refused")
        if libc.syscall(ctypes.c_long(restrict), handle, 0) < 0:
            raise OSError(ctypes.get_errno(), "landlock restriction refused")
    finally:
        os.close(parent)
        os.close(handle)
    return True


def _windows_security() -> Any:

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    advapi.SetNamedSecurityInfoW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_int,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    advapi.SetNamedSecurityInfoW.restype = ctypes.c_uint32
    advapi.GetNamedSecurityInfoW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_int,
        ctypes.c_uint32,
        *[ctypes.POINTER(ctypes.c_void_p)] * 5,
    ]
    advapi.GetNamedSecurityInfoW.restype = ctypes.c_uint32
    return advapi


def _set_label(path: str, sacl: object, advapi: Any = None) -> None:
    advapi = advapi or _windows_security()
    # SE_FILE_OBJECT, LABEL_SECURITY_INFORMATION
    result = advapi.SetNamedSecurityInfoW(path, 1, 0x10, None, None, None, sacl)
    if result:
        raise ctypes.WinError(result)


UNLABELABLE = "task_control.plugin_staging_unlabelable"


class _Trustee(ctypes.Structure):
    _fields_ = [
        ("multiple", ctypes.c_void_p),
        ("operation", ctypes.c_int),
        ("form", ctypes.c_int),
        ("kind", ctypes.c_int),
        ("name", ctypes.c_void_p),
    ]


class _ExplicitAccess(ctypes.Structure):
    _fields_ = [
        ("permissions", ctypes.c_uint32),
        ("mode", ctypes.c_int),
        ("inheritance", ctypes.c_uint32),
        ("trustee", _Trustee),
    ]


def token_owners() -> tuple[str, str]:
    """This process's user and its token's default owner, the owner of every object it makes, as
    string SIDs. They differ for an elevated administrator, whose default owner is
    the Administrators group (S-1-5-32-544)."""
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    advapi.OpenProcessToken.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi.GetTokenInformation.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint32),
    ]
    advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
    token = ctypes.c_void_p()
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x8, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())  # TOKEN_QUERY

    def sid(kind: int) -> str:  # TokenUser (1) and TokenOwner (4) each begin with the SID
        size, text = ctypes.c_uint32(), ctypes.c_wchar_p()
        advapi.GetTokenInformation(token, kind, None, 0, ctypes.byref(size))  # its size
        held = ctypes.create_string_buffer(size.value)
        if not advapi.GetTokenInformation(token, kind, held, size, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        if not advapi.ConvertSidToStringSidW(
            ctypes.c_void_p.from_buffer(held).value, ctypes.byref(text)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return str(text.value)
        finally:
            kernel.LocalFree(ctypes.cast(text, ctypes.c_void_p))

    try:
        return sid(1), sid(4)
    finally:
        kernel.CloseHandle(token)


def _grant_write_owner(path: str) -> None:
    """Grant this process's user WRITE_OWNER on a folder it owns, inherited by everything made in
    it, so it may label the folder and clear the labels a Low child left (issue 1202-C2-8). It owns
    the folder as its user or as its token's default owner (an elevated administrator's folders
    are the Administrators group's). A data volume's default ACL grants a non-elevated user only
    Authenticated Users (M), which has no WRITE_OWNER; the owner's implicit WRITE_DAC makes this
    grant. Only this folder's DACL changes; a folder another
    account owns, or whose DACL its owner may not change, refuses by name."""
    advapi = _windows_security()
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    advapi.SetEntriesInAclW.argtypes = [
        ctypes.c_uint32,
        ctypes.POINTER(_ExplicitAccess),
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi.SetEntriesInAclW.restype = ctypes.c_uint32
    advapi.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
    advapi.ConvertStringSidToSidW.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_void_p)]
    owner, dacl, descriptor = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    owned, sid, granted = ctypes.c_wchar_p(), ctypes.c_void_p(), ctypes.c_void_p()
    # SE_FILE_OBJECT, OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION
    found = advapi.GetNamedSecurityInfoW(
        path, 1, 0x5, ctypes.byref(owner), None, ctypes.byref(dacl), None, ctypes.byref(descriptor)
    )
    if found == 5:  # ERROR_ACCESS_DENIED: no READ_CONTROL, as an OWNER RIGHTS entry may withhold
        raise Refused(UNLABELABLE, f"{path}'s owner and permissions cannot be read by this user")
    if found:
        raise ctypes.WinError(found)
    try:
        if not advapi.ConvertSidToStringSidW(owner, ctypes.byref(owned)):
            raise ctypes.WinError(ctypes.get_last_error())
        user, default = token_owners()
        if owned.value not in (user, default):  # what this process makes is its default owner's
            raise Refused(
                UNLABELABLE,
                f"{path} is owned by {owned.value}, not this user {user}"
                f" or its default owner {default}",
            )
        if not advapi.ConvertStringSidToSidW(user, ctypes.byref(sid)):
            raise ctypes.WinError(ctypes.get_last_error())
        # WRITE_OWNER, GRANT_ACCESS, (OI)(CI); TRUSTEE_IS_SID, TRUSTEE_IS_USER
        access = _ExplicitAccess(0x80000, 1, 0x3, _Trustee(None, 0, 0, 1, sid.value))
        made = advapi.SetEntriesInAclW(1, ctypes.byref(access), dacl, ctypes.byref(granted))
        if made:
            raise ctypes.WinError(made)
        # SE_FILE_OBJECT, DACL_SECURITY_INFORMATION
        result = advapi.SetNamedSecurityInfoW(path, 1, 0x4, None, None, granted, None)
        if (
            result == 5
        ):  # ERROR_ACCESS_DENIED: an OWNER RIGHTS entry, say, took the owner's WRITE_DAC
            raise Refused(UNLABELABLE, f"{path}'s permissions cannot be changed by its owner")
        if result:
            raise ctypes.WinError(result)
    finally:
        for held in (granted, sid, owned, descriptor):
            kernel.LocalFree(ctypes.cast(held, ctypes.c_void_p))


_FILE_PRIVILEGES = ("SeBackupPrivilege", "SeRestorePrivilege", "SeTakeOwnershipPrivilege")
"""The privileges that supersede a file's DACL: reading, writing and taking any file whatever it
grants. A token launched over SSH, or by a service, may hold them enabled."""


class _PrivilegeEntry(ctypes.Structure):
    _fields_ = [("low", ctypes.c_uint32), ("high", ctypes.c_int32), ("attributes", ctypes.c_uint32)]


def _drop_file_privileges() -> None:
    """Remove the privileges that supersede a file's DACL (`_FILE_PRIVILEGES`) from this child's
    token before it touches its staging folder, so the folder's DACL decides what it may read,
    change or label, and a DACL its owner may not read or change refuses by name, whatever token
    launched it. A token that never held one is left as it is."""
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    advapi.OpenProcessToken.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi.LookupPrivilegeValueW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_void_p]

    class Privileges(ctypes.Structure):
        _fields_ = [
            ("count", ctypes.c_uint32),
            ("privileges", _PrivilegeEntry * len(_FILE_PRIVILEGES)),
        ]

    advapi.AdjustTokenPrivileges.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.POINTER(Privileges),
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    removed = Privileges(len(_FILE_PRIVILEGES))
    for entry, name in zip(removed.privileges, _FILE_PRIVILEGES, strict=True):
        if not advapi.LookupPrivilegeValueW(None, name, ctypes.byref(entry)):
            raise ctypes.WinError(ctypes.get_last_error())
        entry.attributes = 0x4  # SE_PRIVILEGE_REMOVED
    token = ctypes.c_void_p()
    # TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x28, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:  # ERROR_NOT_ALL_ASSIGNED, for a privilege the token never held, is no failure
        if not advapi.AdjustTokenPrivileges(token, 0, ctypes.byref(removed), 0, None, None):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(token)


def label_low(path: str) -> None:
    """Label a folder Low, inherited by everything made in it, so a Low process may write there.
    The label needs WRITE_OWNER, which the folder first grants its owner (`_grant_write_owner`)."""
    _grant_write_owner(path)
    advapi = _windows_security()
    descriptor, sacl = ctypes.c_void_p(), ctypes.c_void_p()
    present, defaulted = ctypes.c_int(), ctypes.c_int()
    if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        "S:(ML;OICI;NW;;;LW)", 1, ctypes.byref(descriptor), None
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not advapi.GetSecurityDescriptorSacl(
            descriptor, ctypes.byref(present), ctypes.byref(sacl), ctypes.byref(defaulted)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        _set_label(path, sacl)
    finally:
        ctypes.windll.kernel32.LocalFree(descriptor)


UNCLEARED = "task_control.plugin_staging_label_uncleared"


def _labelled(advapi: Any, path: str) -> bool:
    """Whether a file or folder carries an integrity label, read with the READ_CONTROL its owner
    holds. A folder the child never labelled (it stopped before `label_low`) carries none."""
    sacl, descriptor = ctypes.c_void_p(), ctypes.c_void_p()
    # SE_FILE_OBJECT, LABEL_SECURITY_INFORMATION
    found = advapi.GetNamedSecurityInfoW(
        path, 1, 0x10, None, None, None, ctypes.byref(sacl), ctypes.byref(descriptor)
    )
    if found:
        raise ctypes.WinError(found)
    try:  # an ACL's AceCount is the WORD at offset 4
        return bool(sacl.value) and ctypes.c_uint16.from_address(sacl.value + 4).value > 0
    finally:
        ctypes.windll.kernel32.LocalFree(descriptor)


def clear_labels(path: str) -> None:
    """Remove the integrity labels from an invocation's staging folder and every entry in it,
    links not followed, so nothing a Low child left stays writable at Low once it is committed.
    The folder is the invocation's own (`plugin_staging.staging_folder` makes it, refusing one
    already there), so every label in it is this run's; an entry without one is left as it is.
    A label this user cannot read or clear refuses by name."""
    advapi = _windows_security()  # bound once for the whole traversal
    empty = (ctypes.c_byte * 8)()
    if not advapi.InitializeAcl(empty, ctypes.sizeof(empty), 2):  # ACL_REVISION
        raise ctypes.WinError(ctypes.get_last_error())

    def named(entry: str, verb: str, error: OSError) -> Refused:
        if getattr(error, "winerror", None) != 5:  # ERROR_ACCESS_DENIED
            raise error
        return Refused(UNCLEARED, f"{entry}'s Low label cannot be {verb} by this user")

    def clear(entry: str) -> None:
        try:
            if not _labelled(advapi, entry):
                return
        except OSError as error:
            raise named(entry, "read", error) from error
        try:
            _set_label(entry, empty, advapi)
        except OSError as error:
            raise named(entry, "cleared", error) from error

    clear(path)
    for folder, names, files in os.walk(path, onerror=_raise):
        for name in names + files:
            entry = os.path.join(folder, name)
            if not os.lstat(entry).st_file_attributes & 0x400:  # FILE_ATTRIBUTE_REPARSE_POINT
                clear(entry)  # a link's label call would reach its target


def _raise(error: OSError) -> None:
    raise error


def _lower_to_low_integrity() -> None:

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    advapi.OpenProcessToken.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi.ConvertStringSidToSidW.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_void_p)]
    advapi.SetTokenInformation.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_uint32,
    ]
    advapi.GetLengthSid.argtypes = [ctypes.c_void_p]

    class Label(ctypes.Structure):
        _fields_ = [("sid", ctypes.c_void_p), ("attributes", ctypes.c_uint32)]

    token, sid = ctypes.c_void_p(), ctypes.c_void_p()
    # TOKEN_ADJUST_DEFAULT | TOKEN_QUERY
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x88, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not advapi.ConvertStringSidToSidW("S-1-16-4096", ctypes.byref(sid)):  # Low
            raise ctypes.WinError(ctypes.get_last_error())
        label = Label(sid, 0x20)  # SE_GROUP_INTEGRITY
        size = ctypes.sizeof(label) + advapi.GetLengthSid(sid)
        if not advapi.SetTokenInformation(token, 25, ctypes.byref(label), size):
            raise ctypes.WinError(ctypes.get_last_error())  # TokenIntegrityLevel
    finally:
        kernel.LocalFree(sid)
        kernel.CloseHandle(token)


def install(
    guard: Guard,
    add: Callable[[Callable[[str, tuple[Any, ...]], None]], None] = sys.addaudithook,
    audit: Callable[[str], None] = sys.audit,
) -> None:
    """Add the guard as an audit hook and prove it hears an event, or refuse the start: an
    earlier hook may refuse the registration, CPython may then add nothing silently, and an
    earlier hook may raise on the probe itself."""
    try:
        add(guard)
        audit(PROBE)
    except Exception as error:
        raise Refused("task_control.plugin_guard_unavailable", str(error)) from error
    if not guard.active:
        raise Refused("task_control.plugin_guard_unavailable", "the audit hook heard nothing")


def hold_system_facts() -> None:
    """On Windows, ask the system's facts once, under the hook and before anything else asks:
    platform keeps them, so a later ask (pandas asks at import) is answered from them. Should the
    system's WMI query fail, platform's fallback starts `ver` in a shell; the hook refuses its first
    step, opening the null device, so no process starts and platform answers from
    sys.getwindowsversion. Those refusals are this child's own, never the plugin's: `serve` clears
    them before the plugin's sources can be found."""
    if sys.platform == "win32":
        platform.uname()


def read_slice(path: str) -> dict[str, Any]:
    """A Parquet slice's one row, as the parameters it holds in their JSON shape."""
    import pyarrow.parquet as pq  # lazy: only a slice given as Parquet

    table = pq.read_table(path)
    return {
        name: column[0].as_py()
        for name, column in zip(table.column_names, table.columns, strict=True)
    }


def serve(
    params: Mapping[str, Any], started: Callable[[], None], stream: Any = None
) -> dict[str, Any]:
    """Confine, guard, load and run the plugin; its answer is staged as `output.json`. A held
    run calls `started` before the plugin runs and, after it, holds until its parent closes
    the request stream: the parent's release, or the tree's end. A data source (`source`) asks
    its parent on `stream` and stages its rows as a file (`source_child`)."""
    from alphalattice.kernel.telemetry import (  # lazy: a library's Python has none of ours
        lifetime_peak_bytes,
        private_bytes,
    )
    from alphalattice.protocols.plugin_contract import ExecutionContext  # lazy: as above

    staging = os.fspath(Path(params["staging_dir"]).resolve())
    lease = params["context"]["lease"]
    confine(staging, lease)
    sources = Sources({path: base64.b64decode(body) for path, body in params["sources"].items()})
    guard = Guard(
        staging,
        network=bool(lease["network"]),
        environment=environment_folders(),
    )
    install(guard)
    hold_system_facts()
    given = read_slice(params["slice"]) if params.get("slice") else params["params"]
    source, staged = params.get("source"), None
    if source:
        from alphalattice.control.task_control import (  # lazy: a data source, before its modules
            source_child,
        )
    guard.refusals.clear()  # the warm-up's own, never the plugin's
    # the plugin's own sources become findable only now, after the child's trusted steps
    sources.guard, guard.finder = guard, sources
    sys.meta_path.insert(0, sources)
    hold = bool(params.get("hold"))
    if hold:
        started()
    started = time.perf_counter()
    try:
        context = ExecutionContext.model_validate_json(
            json.dumps({**params["context"], "staging_dir": staging})
        )
        module, _, function = params["entry"].partition(":")
        call = getattr(importlib.import_module(module), function)
        if source:
            line = source_child.HostLine(stream)
            staged = source_child.run(call, given, source, context.staging_dir, line)
        else:
            output = call(given, context)
            if not guard.refusals:
                with open(os.path.join(staging, "output.json"), "x", encoding="utf-8") as answer:
                    json.dump(output, answer, sort_keys=True, allow_nan=False)
    except Exception as error:
        if not guard.refusals:
            if source and isinstance(error, source_child.RowsInvalid):
                raise Refused("task_control.source_rows_invalid", str(error)) from error
            raise Refused(
                "task_control.plugin_failed", f"{type(error).__name__}: {error}"
            ) from error
    if (
        hold and not source
    ):  # alive, its plugin run, until its parent releases it or its cancel ends the tree
        sys.stdin.buffer.read()
    if guard.refusals:
        first = guard.refusals[0]
        raise Refused(first["code"], first["detail"], guard.refusals)
    # Its peak memory is its tree's, which its parent's spawn owner reads. At its end it reads
    # once the high-water mark its system keeps for it (Windows, macOS; Linux keeps none), which
    # proves its lease where no native limit holds it, and what it holds now, for a run that ended
    # before its owner's first reading.
    wall_ms = round((time.perf_counter() - started) * 1000)
    held = {"lifetime_peak_bytes": lifetime_peak_bytes(), "private_bytes": private_bytes()}
    return {"wall_ms": wall_ms, **held, **({} if staged is None else {"staged": staged})}


class HeldKey(str):
    """A person's key as a library is given it: the value itself, which no print of it shows."""

    def get_secret_value(self) -> str:
        """The value, for a library that takes its keys sealed."""
        return str.__str__(self)

    def __repr__(self) -> str:
        """A place for the key and not the key."""
        return "KEY"


def library(params: Mapping[str, Any]) -> dict[str, Any]:
    """Confine this child, call what `params["call"]` names of the library and write its answer.

    The call names a module, the steps from it (each a name, called with its values where it has
    any) and what each step is asked `each`: the steps run once for each name, whose place in the
    values is `NAME` as the key's is `KEY`. The answer is one list a name, null where the library
    raised what the call says means that it holds nothing. The key is taken out of it, however an
    answer may spell it (`hides`), before it is written.
    """
    staging = os.fspath(Path(params["staging_dir"]).resolve())
    confine(staging, {**params["lease"], "network": True})
    if sys.platform != "win32":  # a killed Host's Job ends it there; here its own clock does
        signal.alarm(math.ceil(params["lease"]["timeout_ms"] / 1000) + 1)
    guard = Guard(
        staging, network=False, environment=environment_folders(), gate=int(params["gate"])
    )
    install(guard)
    # Its packages, and the start-up files they bring, are let in only now, under the hook.
    site.main()
    hold_system_facts()
    guard.refusals.clear()  # the warm-up's own, never the library's
    began, call, key = time.perf_counter(), params["call"], params.get("key")

    def hidden(text: str) -> str:
        for one in params["hides"]:
            text = text.replace(one, "KEY")
        return text

    values = {"KEY": None if key is None else HeldKey(key)}
    found: dict[str, Any] = {}
    try:
        module = importlib.import_module(call["module"])
        for name in call["each"]:
            try:
                found[name] = plain(steps(module, call["steps"], {**values, "NAME": name}))
            except Exception as error:
                if type(error).__name__ not in call["absent"]:
                    raise
                found[name] = None
        with open(os.path.join(staging, params["answer"]), "x", encoding="utf-8") as answer:
            answer.write(hidden(json.dumps(found, allow_nan=False)))  # it never stood in a file
    except Exception as error:
        raise Refused(
            "task_control.source_library_failed",
            hidden(f"{type(error).__name__}: {error}"),
            [{name: hidden(said) for name, said in one.items()} for one in guard.refusals],
        ) from error
    # Its Python has nothing of ours that reads a process's memory; its tree's owner holds that.
    unread = {"lifetime_peak_bytes": None, "private_bytes": None}
    return {"wall_ms": round((time.perf_counter() - began) * 1000), **unread}


def steps(found: Any, steps: Sequence[Mapping[str, Any]], values: Mapping[str, Any]) -> Any:
    """What a call's steps come to: each read by its name, called where it has values, awaited."""
    for step in steps:
        found = getattr(found, step["name"])
        if "with" in step:
            found = found(**_filled(step["with"], values))
        if hasattr(found, "__await__"):
            import asyncio  # lazy: a library whose calls are awaited

            found = asyncio.run(_awaited(found))
    return found


async def _awaited(found: Any) -> Any:
    return await found


def _filled(given: Any, values: Mapping[str, Any]) -> Any:
    """What a step is called with, `$NAME` and `$KEY` put in their places."""
    if isinstance(given, dict):
        return {name: _filled(value, values) for name, value in given.items()}
    if isinstance(given, list):
        return [_filled(one, values) for one in given]
    if isinstance(given, str) and given[:1] == "$" and given[1:] in values:
        return values[given[1:]]
    return given


def plain(value: Any) -> Any:
    """A library's answer as JSON holds it: a table as its rows, a model as its fields, a day as it
    is written, and a number that is none as null."""
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Mapping):
        return {str(name): plain(one) for name, one in value.items()}
    if hasattr(value, "to_dict") and hasattr(value, "columns"):
        return plain(value.to_dict("records"))
    if hasattr(value, "model_dump"):
        return plain(value.model_dump())
    if hasattr(value, "isoformat"):
        return None if value != value else value.isoformat()  # a missing day is no day
    if hasattr(value, "item"):
        return plain(value.item())
    return [plain(one) for one in value]


def _notify(answer: Any) -> None:
    """Send the held child's started notification on its answer stream at once."""
    print(STARTED_NOTICE, file=answer, flush=True)


def main() -> int:
    """Answer the one request on standard input on the standard output this child set aside."""
    request = json.loads(sys.stdin.buffer.readline())
    answer = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    response: dict[str, Any] = {"jsonrpc": "2.0", "id": request.get("id")}
    try:
        if request.get("jsonrpc") == "2.0" and request.get("method") == "library.run":
            response["result"] = library(request["params"])
        elif request.get("jsonrpc") == "2.0" and request.get("method") == "plugin.run":
            response["result"] = serve(request["params"], lambda: _notify(answer), answer)
        else:
            raise Refused("task_control.plugin_child_unanswered", "not a plugin.run request")
    except Refused as refusal:
        response["error"] = {
            "code": -32000,
            "message": str(refusal),
            "data": {
                "code": refusal.code,
                "detail": refusal.detail,
                "refusals": list(refusal.refusals),
            },
        }
    answer.write(json.dumps(response) + "\n")
    answer.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
