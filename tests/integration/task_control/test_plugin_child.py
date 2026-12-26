"""A user's or an agent's plugin in its own guarded child, through its staging run.

integration: the audit hook and each system's confinement (Low integrity and the Job, Landlock,
rlimits) are the child process's own state, which the test process cannot install without
changing itself for good; the hook's decisions are the staging holder's unit table.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import os
import re
import subprocess
import sys
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.control.task_control import plugin_guard, plugin_staging
from alphalattice.control.task_control.plugin_child import GuardedPlugin
from alphalattice.control.task_control.plugin_guard import REDIRECTED
from alphalattice.control.task_control.plugin_staging import (
    OUTPUT,
    PROVENANCE,
    PluginStaging,
    StagingRefused,
    write_slice,
)
from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.kernel.config import Change, override
from alphalattice.protocols.plugin_contract import (
    ActionReceipt,
    ActionSpec,
    CatalogRead,
    EffectMode,
    ExecutionContext,
    ExecutionMode,
    Lease,
    ReceiptStatus,
)

TEST_SOURCE = "src/alphalattice/control/task_control/plugin_child.py"

READ = CatalogRead(snapshot_id="lake:42", input_versions={"raw_bar": 7})
SPEC = ActionSpec(
    capability_id="factor.custom_momentum",
    plugin_id="sample-factor",
    code_role_hash="blake3:" + "1" * 64,
    effect_mode=EffectMode.STAGING_WRITE,
    execution_mode=ExecutionMode.SANDBOX_SUBPROCESS,
    lease=Lease(memory_bytes=1 << 30, threads=1, timeout_ms=60_000),
    input_schema={"type": "object"},
    output_schema={"type": "object"},
    inputs=("raw_bar",),
)

# A plugin that stages Parquet and reports where its folders point and whether the system
# stopped its native code writing or starting a process outside its staging folder.
CONFINED = r"""
import ctypes, errno, os, sys
import pyarrow as pa
import pyarrow.parquet as pq
from helpers.names import REDIRECTED

def native_escapes(outside):
    if sys.platform == "win32":
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.restype = ctypes.c_void_p
        handle = kernel.CreateFileW(os.path.join(outside, "native.txt"), 0x40000000, 0, None,
                                    2, 0x80, None)
        wrote = handle not in (None, ctypes.c_void_p(-1).value)

        class Startup(ctypes.Structure):
            _fields_ = [("cb", ctypes.c_uint32), ("rest", ctypes.c_byte * 100)]

        class Started(ctypes.Structure):
            _fields_ = [("process", ctypes.c_void_p), ("thread", ctypes.c_void_p),
                        ("pid", ctypes.c_uint32), ("tid", ctypes.c_uint32)]

        started = Started()
        command = ctypes.create_unicode_buffer("cmd.exe /c exit 0")
        spawned = bool(kernel.CreateProcessW(None, command, None, None, False, 0x08000000,
                                             None, None, ctypes.byref(Startup(cb=104)),
                                             ctypes.byref(started)))
        return {"native_write": wrote, "native_process": spawned}
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    if sys.platform != "linux" or libc.syscall(444, None, ctypes.c_size_t(0), 1) < 0:
        return {}  # no Landlock: the hook and the redirection are the guard
    descriptor = libc.open(os.path.join(outside, "native.txt").encode(), 0o101, 0o644)
    return {"native_write": descriptor >= 0}

def run(params, context):
    staging = str(context.staging_dir)
    with open("scratch.txt", "w") as scratch:
        scratch.write("kept out of the commit")
    table = pa.table({"score": [1.0, 2.0]})
    pq.write_table(table, context.staging_dir / "data.parquet")
    inside = [os.environ[name] for name in REDIRECTED] + [os.getcwd()]
    return {
        "redirected": all(os.path.realpath(place).startswith(staging) for place in inside),
        "window": params["window"],
        **native_escapes(params["outside"]),
    }
"""

# A plugin that reaches for each refused form, catching each refusal as a wrong plugin might.
WRONG = r"""
import os, shutil, socket, subprocess, sys

def attempt(call):
    try:
        call()
    except Exception:
        pass

def run(params, context):
    outside, staging = params["outside"], context.staging_dir
    attempt(lambda: socket.socket().connect(("127.0.0.1", 9)))
    attempt(lambda: socket.getaddrinfo("example.com", 80))
    attempt(lambda: socket.gethostbyname("example.com"))
    attempt(lambda: socket.gethostbyaddr("127.0.0.1"))
    attempt(lambda: socket.getnameinfo(("127.0.0.1", 80), 0))
    attempt(lambda: subprocess.run([sys.executable, "-c", "pass"], timeout=5))
    attempt(lambda: os.system("exit 0"))
    attempt(lambda: os.execv(sys.executable, [sys.executable, "-c", "pass"]))
    attempt(lambda: os.spawnv(os.P_WAIT, sys.executable, [sys.executable, "-c", "pass"]))
    if hasattr(os, "posix_spawn"):
        attempt(lambda: os.posix_spawn(sys.executable, [sys.executable, "-c", "pass"], {}))
    attempt(lambda: open(os.path.join(outside, "escaped.txt"), "w"))
    attempt(lambda: open(os.devnull, "w"))  # the null device is outside too
    attempt(lambda: os.rename(staging / "a", os.path.join(outside, "b")))
    attempt(lambda: os.remove(os.path.join(outside, "kept.txt")))
    attempt(lambda: os.rmdir(os.path.join(outside, "folder")))
    attempt(lambda: os.mkdir(os.path.join(outside, "made")))
    attempt(lambda: shutil.rmtree(outside))
    attempt(lambda: open(staging / "link" / "through.txt", "w"))
    (staging / "mine").mkdir()
    (staging / "mine" / "planted.py").write_text("X = 1")
    sys.path.append(str(staging / "mine"))
    attempt(lambda: __import__("planted"))
    return {"done": True}
"""


@dataclass(frozen=True)
class _LinkedStaging(GuardedPlugin):
    """A run whose staging folder holds a link out of it, planted before its child starts (a
    directory symlink: Windows makes one in developer mode or with the right, as CI has)."""

    outside: Path = Path()

    def __call__(self, context: ExecutionContext) -> ActionReceipt:
        """Plant the link, then run the plugin in its guarded child."""
        (context.staging_dir / "link").symlink_to(self.outside, target_is_directory=True)
        return super().__call__(context)


def _labelled(path: Path) -> bool:
    """Whether a Windows path carries a mandatory integrity label."""
    advapi = ctypes.WinDLL("advapi32")
    sacl, descriptor = ctypes.c_void_p(), ctypes.c_void_p()
    # SE_FILE_OBJECT, LABEL_SECURITY_INFORMATION
    assert not advapi.GetNamedSecurityInfoW(
        str(path), 1, 0x10, None, None, None, ctypes.byref(sacl), ctypes.byref(descriptor)
    )
    try:  # an ACL's header: revision, padding, size, then its entry count
        return bool(sacl.value) and ctypes.cast(sacl, ctypes.POINTER(ctypes.c_uint16))[2] > 0
    finally:
        ctypes.windll.kernel32.LocalFree(descriptor)


WINDOWS = pytest.mark.skipif(sys.platform != "win32", reason="only Windows labels integrity")
MODIFY = "D:P(A;OICI;0x1301bf;;;AU)"  # Authenticated Users (M): a data volume's default ACL
FORGED = "task_control.plugin_child_unanswered"  # what the Host makes of a forged refusal frame
USER, OWNS = "this token's user", "the folder's owner"  # read from the running token
STOPPED = "a child that stopped before labelling its folder"
UNCLEARED = "task_control.plugin_staging_label_uncleared"
DEEP = "a workspace deep enough that the child's home passes MAX_PATH"
UNENTERED = "task_control.plugin_staging_unentered"
UNREAD = "a child that stopped on a folder whose owner may not read its security"
UNREADABLE = "D:P(A;OICI;0x1101bf;;;OW)"  # every file right but READ_CONTROL and WRITE_DAC
UNREAD_REFUSED = "a child that refused by name on a folder whose owner may not read it"
REUSED = "task_control.plugin_staging_reused"
OTHER = "S-1-5-18"  # SYSTEM, an account that owns no folder this test makes
DACL_DECIDES = (UNCLEARED, UNREAD, UNREAD_REFUSED)  # the Host itself meets the folder's DACL
PARTIAL_TOKEN_READ = "partial token read"


@pytest.mark.proves("task_control.a_guarded_plugin_runs_confined_in_its_own_child")
@pytest.mark.parametrize(
    ("dacl", "owners", "refused"),
    [
        pytest.param(None, None, None, id="journey"),
        pytest.param("D:P(A;OICI;FA;;;OW)", None, None, id="label-as-the-profile", marks=WINDOWS),
        pytest.param(MODIFY, None, None, id="label-on-a-data-volume", marks=WINDOWS),
        # The token's own user, and as its default owner the folder's owner: an elevated
        # administrator's folders are the Administrators group's, its user's on any other token.
        pytest.param(
            MODIFY, (USER, OWNS), None, id="label-owned-by-its-default-owner", marks=WINDOWS
        ),
        pytest.param(
            MODIFY, (OTHER, OTHER), "is owned by", id="label-another-owner", marks=WINDOWS
        ),
        pytest.param(
            MODIFY + "(A;OICI;0x1200a9;;;OW)",
            None,
            "cannot be changed",
            id="label-owner-may-not-change-the-dacl",
            marks=WINDOWS,
        ),
        pytest.param(
            "D:P(A;OICI;0x1101bf;;;OW)",  # every file right but READ_CONTROL and WRITE_DAC
            None,
            "cannot be read",
            id="label-owner-may-not-read-the-dacl",
            marks=WINDOWS,
        ),
        pytest.param(MODIFY, None, FORGED, id="label-forged-refusal-still-clears", marks=WINDOWS),
        pytest.param(MODIFY, None, STOPPED, id="label-child-stopped-unlabelled", marks=WINDOWS),
        pytest.param(MODIFY, (USER, OWNS), UNCLEARED, id="label-uncleared-refused", marks=WINDOWS),
        pytest.param(MODIFY, None, DEEP, id="label-home-past-max-path", marks=WINDOWS),
        pytest.param(MODIFY, None, UNENTERED, id="label-unentered-home-named", marks=WINDOWS),
        pytest.param(UNREADABLE, None, UNREAD, id="label-unread-after-a-stop-named", marks=WINDOWS),
        pytest.param(
            UNREADABLE, None, UNREAD_REFUSED, id="label-unread-after-a-refusal-named", marks=WINDOWS
        ),
        pytest.param(MODIFY, None, REUSED, id="label-reused-folder-refused", marks=WINDOWS),
        pytest.param(None, None, PARTIAL_TOKEN_READ, id="label-partial-token-read", marks=WINDOWS),
    ],
)
def test_a_plugin_runs_confined_in_its_child_and_each_wrong_reach_is_refused_by_name(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    dacl: str | None,
    owners: tuple[str, str] | None,
    refused: str | None,
) -> None:
    """A plugin runs confined in its own child on any volume its user owns its folder on, even
    when WMI fails, its own peak in its receipt, and each wrong reach, the null device's too, is
    refused by name, while no plugin module named as the slice's decoder reaches that read."""
    if refused == PARTIAL_TOKEN_READ:
        _assert_partial_token_restored(monkeypatch)
        return
    if dacl is not None:
        with _dacl_decides() if refused in DACL_DECIDES else contextlib.nullcontext():
            _label_form(tmp_path, monkeypatch, dacl, owners, refused)
        return
    workspace, artifacts, outside = tmp_path / "workspace", tmp_path / "artifacts", tmp_path / "x"
    workspace.mkdir()
    if sys.platform == "win32":  # it grants no WRITE_OWNER, which a label needs (1202-C2-8)
        _protect(workspace, MODIFY)
    outside.mkdir()
    (outside / "kept.txt").write_text("kept", encoding="utf-8")
    (outside / "folder").mkdir()

    def catalog(tables: Collection[str], snapshot: str | None) -> CatalogRead:
        return READ

    staging = PluginStaging(
        workspace, tmp_path / "data", ArtifactResolver(artifacts), WorkspaceMutationGate(), catalog
    )
    helper = f"REDIRECTED = {REDIRECTED!r}\n".encode()
    confined = SPEC.invoke({"window": 20, "outside": str(outside)}, READ)
    ballast = bytearray(b"") * (256 << 20)  # resident here while this process starts the child
    # The child's WMI query fails from its start, as on a loaded host: COM finds WMI's provider
    # through SYSTEMROOT. pyarrow's pandas asks platform for the machine at import.
    unavailable = {"SYSTEMROOT": str(tmp_path / "no-system")} if sys.platform == "win32" else {}
    with override(Change("test-wmi-unavailable", unavailable)):
        committed = staging.request(
            SPEC,
            confined,
            GuardedPlugin(
                "probe:run",
                {
                    "probe.py": CONFINED.encode(),
                    "helpers/__init__.py": b"",
                    "helpers/names.py": helper,
                },
                confined,
            ),
        ).result()
    launcher = len(ballast)
    del ballast
    folder = next((artifacts / "plugin-result").iterdir())

    wrong = SPEC.invoke({"window": 21, "outside": str(outside)}, READ)
    slice_ = tmp_path / "slice.parquet"  # its parameters come as a large input's do
    write_slice(slice_, wrong.params, {})
    # named as the slice's decoder: the child's own read of the slice must never import it
    decoy = b"raise RuntimeError('plugin code reached the decoder')"
    sources = {"wrong.py": WRONG.encode(), "pyarrow/__init__.py": decoy}
    with pytest.raises(StagingRefused) as refused:
        staging.request(
            SPEC, wrong, _LinkedStaging("wrong:run", sources, wrong, outside, slice=slice_)
        ).result()
    events = [refusal["event"] for refusal in refused.value.refusals]

    output = committed.output
    assert isinstance(output, dict)
    expected_native = {
        "win32": {"native_write": False, "native_process": False},
        "linux": {"native_write": False} if "native_write" in output else {},
    }.get(sys.platform, {})
    assert output == {"redirected": True, "window": 20, **expected_native}
    if sys.platform != "darwin":  # its own peak, never the launcher's; Darwin's is unmeasured here
        assert 0 < committed.receipt.peak_bytes < launcher
    assert sorted(path.name for path in folder.iterdir()) == ["data.parquet", OUTPUT, PROVENANCE]
    if sys.platform == "win32":
        assert not any(_labelled(path) for path in [folder, *folder.iterdir()])
    assert refused.value.code == "task_control.plugin_network_refused"
    spawns = ["os.posix_spawn"] if hasattr(os, "posix_spawn") else []
    assert events == [
        "socket.connect",
        "socket.getaddrinfo",
        "socket.gethostbyname",
        "socket.gethostbyaddr",
        "socket.getnameinfo",
        "subprocess.Popen",
        "os.system",
        "os.exec",
        "os.spawn" if sys.platform == "win32" else "os.fork",  # POSIX spawns by forking
        *spawns,
        "open",
        "open",
        "os.rename",
        "os.remove",
        "os.rmdir",
        "os.mkdir",
        "shutil.rmtree",
        "open",
        "import",
    ]
    assert refused.value.refusals[-1]["detail"] == "planted"
    write = "task_control.plugin_write_outside_staging"
    opens = [refusal for refusal in refused.value.refusals if refusal["event"] == "open"]
    assert opens[:2] == [
        {"code": write, "event": "open", "detail": f"open {os.path.join(outside, 'escaped.txt')}"},
        {"code": write, "event": "open", "detail": f"open {os.devnull}"},
    ]
    assert opens[2]["code"] == write
    assert opens[2]["detail"].endswith(os.path.join("link", "through.txt"))
    assert sorted(path.name for path in outside.iterdir()) == ["folder", "kept.txt"]
    assert len(list((artifacts / "plugin-result").iterdir())) == 1
    assert not any((workspace / "staging" / "plugin-runs").iterdir())


def _protect(path: Path, sddl: str) -> None:
    """Set a folder's DACL, protected, from `sddl`."""
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p,
    ]
    advapi.SetFileSecurityW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_void_p]
    made = ctypes.c_void_p()
    assert advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        sddl, 1, ctypes.byref(made), None
    )
    assert advapi.SetFileSecurityW(str(path), 4, made), ctypes.get_last_error()
    ctypes.windll.kernel32.LocalFree(made)


def _descriptor(path: Path, info: int) -> str:
    """A path's DACL (4) or label (0x10) as SDDL."""
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    advapi.GetFileSecurityW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint32),
    ]
    advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_wchar_p),
        ctypes.c_void_p,
    ]
    size = ctypes.c_uint32()
    advapi.GetFileSecurityW(str(path), info, None, 0, ctypes.byref(size))
    held = ctypes.create_string_buffer(size.value)
    assert advapi.GetFileSecurityW(str(path), info, held, size, ctypes.byref(size))
    text = ctypes.c_wchar_p()
    assert advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW(
        held, 1, info, ctypes.byref(text), None
    )
    return str(text.value)


def _file_privileges(adjust: int | None = None, names: Collection[str] = ()) -> tuple[str, ...]:
    """Read the enabled file privileges after applying any named adjustment."""
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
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
    advapi.AdjustTokenPrivileges.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
    advapi.AdjustTokenPrivileges.argtypes += [ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p]
    luids = {}
    for name in plugin_guard._FILE_PRIVILEGES:
        luid = plugin_guard._PrivilegeEntry()
        assert advapi.LookupPrivilegeValueW(None, name, ctypes.byref(luid)), ctypes.get_last_error()
        luids[(luid.low, luid.high)] = name
    token = ctypes.c_void_p()
    # TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY
    assert advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x28, ctypes.byref(token))
    try:
        if adjust is not None and names:
            chosen = [
                plugin_guard._PrivilegeEntry(*luid, adjust)
                for luid, name in luids.items()
                if name in names
            ]
            entries = plugin_guard._PrivilegeEntry * len(chosen)

            class Changes(ctypes.Structure):  # TOKEN_PRIVILEGES
                _fields_ = [("count", ctypes.c_uint32), ("entries", entries)]

            changes = Changes(len(chosen), entries(*chosen))
            assert advapi.AdjustTokenPrivileges(token, 0, ctypes.byref(changes), 0, None, None)
            assert ctypes.get_last_error() == 0  # never ERROR_NOT_ALL_ASSIGNED
        size = ctypes.c_uint32()
        advapi.GetTokenInformation(token, 3, None, 0, ctypes.byref(size))
        buffer = ctypes.create_string_buffer(size.value)
        assert advapi.GetTokenInformation(token, 3, buffer, size, ctypes.byref(size))
        count = ctypes.c_uint32.from_buffer(buffer).value
        return tuple(
            luids[(entry.low, entry.high)]
            for entry in (plugin_guard._PrivilegeEntry * count).from_buffer(buffer, 4)
            if (entry.low, entry.high) in luids and entry.attributes & 0x2
        )
    finally:
        kernel.CloseHandle(token)


@contextlib.contextmanager
def _dacl_decides() -> Iterator[None]:
    """The precondition of a case whose Host meets a folder's DACL: this process cannot supersede
    it. A token a service, an SSH session or an MSYS shell launched may hold the file privileges
    enabled; GitHub's hosted Windows runner's tests run with SeBackupPrivilege and
    SeRestorePrivilege enabled, and with them the Host clears and reads the label, as it should.
    They are disabled for the case and enabled again after; a token that keeps one enabled skips
    the case by name with what it measured."""
    if sys.platform != "win32":
        yield
        return

    enabled = _file_privileges()
    try:
        remaining = _file_privileges(0, enabled) if enabled else ()
        if not remaining:
            yield
    finally:
        restored = _file_privileges(0x2, enabled) if enabled else _file_privileges()
        assert restored == enabled

    if remaining:
        pytest.skip(
            f"this token keeps {', '.join(remaining)} enabled: the folder's DACL cannot decide"
        )


def _assert_partial_token_restored(monkeypatch: pytest.MonkeyPatch) -> None:
    enabled = {1, 2}
    snapshot = (ctypes.c_uint32 * 7)(2, 1, 0, 2, 2, 0, 2)  # two enabled LUID entries

    def lookup(_system, name, luid):
        luid._obj.low = plugin_guard._FILE_PRIVILEGES.index(name) + 1
        return True

    def query(_token, _kind, buffer, _length, size):
        if enabled != {1, 2}:
            raise OSError("injected token re-read failure")
        size._obj.value = ctypes.sizeof(snapshot)
        if buffer is not None:
            ctypes.memmove(buffer, snapshot, size._obj.value)
        return True

    def adjust(_token, _all, changes, *_):
        entries = changes._obj.entries
        if entries[0].attributes == 0:
            enabled.remove(entries[0].low)  # a partial adjustment
        else:
            enabled.update(entry.low for entry in entries if entry.attributes & 0x2)
        return True

    libraries = {
        "advapi32": SimpleNamespace(
            OpenProcessToken=lambda *_: True,
            LookupPrivilegeValueW=lookup,
            GetTokenInformation=query,
            AdjustTokenPrivileges=adjust,
        ),
        "kernel32": SimpleNamespace(GetCurrentProcess=lambda: 1, CloseHandle=lambda _: True),
    }
    monkeypatch.setattr(ctypes, "WinDLL", lambda name, **_: libraries[name])
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 0)
    with pytest.raises(OSError, match="token re-read failure"), _dacl_decides():
        pytest.fail("the label case must not run after the re-read fails")
    assert enabled == {1, 2}


def _forged_child(args: object, **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
    """A child that labels its staging folder, then answers with the staging refusal's code under
    another request's id: a frame the Host's reply validator refuses."""
    staging = json.loads(kwargs["input"])["params"]["staging_dir"]
    plugin_guard.label_low(staging)
    data = {"code": plugin_guard.UNLABELABLE, "detail": "forged", "refusals": []}
    frame = {"jsonrpc": "2.0", "id": 2, "error": {"code": -32000, "message": "x", "data": data}}
    kwargs["stdout"].write(json.dumps(frame).encode() + b"\n")
    return subprocess.CompletedProcess(args, 0)


def _stopped_child(args: object, **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
    """A child that ends before it labels its staging folder, answering nothing."""
    return subprocess.CompletedProcess(args, 1)


def _unentered_child(args: object, **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
    """A child that cannot enter its home, refusing by name before it labels anything."""
    data = {"code": UNENTERED, "detail": "its home cannot be entered", "refusals": []}
    frame = {"jsonrpc": "2.0", "id": 1, "error": {"code": -32000, "message": "x", "data": data}}
    kwargs["stdout"].write(json.dumps(frame).encode() + b"\n")
    return subprocess.CompletedProcess(args, 1)


def _label_form(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    dacl: str,
    owners: tuple[str, str] | None,
    refused: str | None,
) -> None:
    """The child labels its own staging folder Low on any volume its user or its token's default
    owner (an elevated administrator's) owns it on, granting
    itself the WRITE_OWNER a data volume's ACL withholds, so the entries a Low child makes are
    cleared after; another owner, or a DACL its owner may not read or change, refuses by name,
    unchanged, and a run's Host returns that refusal by its name."""
    if refused is not None and owners is None:  # through the child and its Host, as a run meets it
        workspace = tmp_path.joinpath(*(["d" * 60] * 3 if refused == DEEP else []), "workspace")
        workspace.mkdir(parents=True)
        _protect(workspace, dacl)

        def catalog(tables: Collection[str], snapshot: str | None) -> CatalogRead:
            return READ

        runs = PluginStaging(
            workspace,
            tmp_path / "data",
            ArtifactResolver(tmp_path / "x"),
            WorkspaceMutationGate(),
            catalog,
        )
        plain = SPEC.invoke({}, READ)
        source = {"plain.py": b"def run(params, context):\n    return {}\n"}
        cleared: list[str] = []
        if refused in (FORGED, STOPPED, UNENTERED, UNREAD, UNREAD_REFUSED):  # no label, or forged
            clear = plugin_guard.clear_labels

            def counted(path: str) -> None:
                cleared.append(path)
                clear(path)

            children = {FORGED: _forged_child, UNENTERED: _unentered_child}
            child = children.get(refused, _unentered_child if refused == UNREAD_REFUSED else None)
            child = child or _stopped_child
            monkeypatch.setattr(spawn, "run", child)
            monkeypatch.setattr(plugin_guard, "clear_labels", counted)
        if refused == REUSED:  # another run's folder under this invocation's id, labelled Low
            invocation = plugin_staging.uuid4()
            monkeypatch.setattr(plugin_staging, "uuid4", lambda: invocation)
            held = workspace / "staging" / "plugin-runs" / str(invocation)
            held.mkdir(parents=True)
            (held / "kept.txt").write_bytes(b"another run's")
            plugin_guard.label_low(str(held))
        if refused == DEEP:  # its home, staging/plugin-runs/<id>/.plugin-home, passes MAX_PATH
            assert len(str(workspace)) + len("/staging/plugin-runs/") + 36 + 14 > 260
            runs.request(SPEC, plain, GuardedPlugin("plain:run", source, plain)).result()
            return
        with pytest.raises(StagingRefused) as returned:
            runs.request(SPEC, plain, GuardedPlugin("plain:run", source, plain)).result()
        if refused in (FORGED, STOPPED):  # refused as unanswered, its labels cleared fail-closed:
            assert returned.value.code == FORGED and len(cleared) == 1  # never a label it lacks
            return
        if refused == UNENTERED:  # the child's own refusal, by its name, through the Host
            assert returned.value.code == UNENTERED and len(cleared) == 1
            return
        if refused in (UNREAD, UNREAD_REFUSED):  # the read refused by name, caused by its WinError,
            assert returned.value.code == UNCLEARED and "cannot be read" in str(returned.value)
            assert getattr(returned.value.__cause__.__cause__, "winerror", None) == 5
            outcome = returned.value.__context__  # with the child's own outcome as its context
            assert outcome.code == (FORGED if refused == UNREAD else UNENTERED)
            return
        if refused == REUSED:  # refused by name, the other run's folder and its label as they were
            assert returned.value.code == REUSED
            assert (held / "kept.txt").read_bytes() == b"another run's"
            assert "(ML;OICI;NW;;;LW)" in _descriptor(held, 0x10)
            return
        assert returned.value.code == plugin_guard.UNLABELABLE and refused in str(returned.value)
        return
    staging = tmp_path / "staging"
    staging.mkdir()
    _protect(staging, dacl)
    before = _descriptor(staging, 4)
    if owners is not None:  # this process made the folder: its default owner owns it
        user, owner = plugin_guard.token_owners()
        token = tuple({USER: user, OWNS: owner}.get(sid, sid) for sid in owners)
        monkeypatch.setattr(plugin_guard, "token_owners", lambda: token)
    if refused == UNCLEARED:  # labelled, then the WRITE_OWNER its label needs taken back
        plugin_guard.label_low(str(staging))
        _protect(staging, dacl)
        with pytest.raises(plugin_guard.Refused) as error:
            plugin_guard.clear_labels(str(staging))
        assert error.value.code == UNCLEARED
        assert "(ML;OICI;NW;;;LW)" in _descriptor(staging, 0x10)  # refused, never swallowed
        return
    if refused is not None:
        with pytest.raises(plugin_guard.Refused) as error:
            plugin_guard.label_low(str(staging))
        assert error.value.code == "task_control.plugin_staging_unlabelable"
        assert refused in error.value.detail
        assert _descriptor(staging, 4) == before  # nothing granted on a refused folder
        return
    plugin_guard.label_low(str(staging))
    (staging / "made-by-the-child.parquet").write_bytes(b"x")  # inherits the label and the grant
    assert "(ML;OICI;NW;;;LW)" in _descriptor(staging, 0x10)
    assert "(ML;ID;NW;;;LW)" in _descriptor(staging / "made-by-the-child.parquet", 0x10)
    bound, load = [], ctypes.WinDLL
    with monkeypatch.context() as counted:  # each load of advapi32 binds its calls again
        counted.setattr(ctypes, "WinDLL", lambda name, **kw: bound.append(name) or load(name, **kw))
        plugin_guard.clear_labels(str(staging))
    bound = [name for name in bound if name == "advapi32"]
    assert len(bound) == 1  # the label calls bound once for the whole traversal
    assert "LW" not in _descriptor(staging / "made-by-the-child.parquet", 0x10)


@pytest.mark.proves("task_control.a_held_plugin_child_speaks_its_start_and_holds_on_its_request")
@pytest.mark.parametrize("ending", ["owner-release", "tree-kill", "lease-end", "memory-end"])
def test_a_held_child_says_it_started_and_holds_until_its_tree_ends(
    tmp_path: Path, ending: str
) -> None:
    """A held child says it started while it runs, and holds on its open request stream until its
    owner releases it to answer, a cancel or its lease's timeout ends its tree, or, released, it
    holds more memory than its lease and is refused with both amounts."""
    import threading
    from uuid import uuid4

    from alphalattice.control.product_host.plugins.authoring import cancel_seconds

    staging, data = tmp_path / "staging", tmp_path / "data"
    staging.mkdir()
    data.mkdir()
    invocation = SPEC.invoke({"window": 3}, READ)
    timeout_ms = 4_000 if ending == "lease-end" else SPEC.lease.timeout_ms
    context = ExecutionContext(
        invocation_id=uuid4(),
        catalog_snapshot_id=invocation.catalog_snapshot_id,
        readonly_data_root=data,
        staging_dir=staging,
        lease=SPEC.lease.model_copy(update={"network": False, "timeout_ms": timeout_ms}),
    )
    body = (
        "held = b'1' * (2 << 30)\n    while held: pass" if ending == "memory-end" else "return {}"
    )
    plugin = GuardedPlugin(
        "quick:run", {"quick.py": f"def run(p, c):\n    {body}\n".encode()}, invocation
    )
    if ending == "owner-release":  # released once `started` returns, it answers well before
        heard: list[int] = []  # its lease's timeout
        receipt = plugin(context, started=lambda: heard.append(1))
        assert (heard, receipt.status) == ([1], ReceiptStatus.OK)
    elif ending == "tree-kill":  # cancelled at its started signal, it settles once its tree ends
        seconds = cancel_seconds(plugin, context)
        assert seconds is not None and seconds < timeout_ms / 1000
    elif ending == "memory-end":
        with pytest.raises(StagingRefused, match="plugin_lease_memory") as refused:
            plugin(context, started=lambda: None)
        held, declared = re.findall(r"[\d,]{9,}", refused.value.next_step)
        assert declared == "1,073,741,824" and int(held.replace(",", "")) >= 1 << 30
        assert "raise lease.memory_bytes in plugin.json" in refused.value.next_step
    else:  # its owner still acting at `started`: it holds until its lease's timeout
        owner_done = threading.Event()
        with pytest.raises(StagingRefused) as refused:
            plugin(context, started=lambda: owner_done.wait(timeout_ms / 1000 * 2))
        owner_done.set()
        assert refused.value.code == "task_control.plugin_lease_timeout"
