"""The native hosts' start of the AlphaLattice server: it answers the host at once and installs the
release behind the answer. `install_smoke.boot_script` renders this file into the hosts' start
command, so it imports only Python's own library and stays short.

A host gives a server 30 seconds to answer, and a first start downloads over 200 MB. So this
process answers the opening questions itself, with the release's own answers, and holds each other
call until the release's server stands. It then gives that server the host's opening and the held
calls, and from there only passes lines on: no call is lost, and none is answered twice. A call
held for `ANSWER_SECONDS` is told how far the install is and to come again.
"""

import base64
import bz2
import contextlib
import ctypes
import hashlib
import http.client
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, BinaryIO

ANSWER_SECONDS = 45  # Codex ends a call after 60 s by default, and no host tells its limit
PAUSES = (10, 20, 40, 80, 160, *(300,) * 12)  # between tries of a failed download: over an hour
LOOK_SECONDS = 60  # a look at uv's cache takes about one
END_SECONDS = 10
AGAIN = "then open a new session in this folder"
REPAIR = f"reinstall the plugin or the project configuration, {AGAIN}"
HANDSHAKES = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
MODERN = "2026-07-28"  # the protocol whose requests each carry their version, with no handshake
META = "io.modelcontextprotocol/"
CAPABILITIES = {
    "resources": {"listChanged": False, "subscribe": False},
    "tools": {"listChanged": False},
}
INDEXES = ["UV_INDEX", "UV_DEFAULT_INDEX", "UV_INDEX_URL", "UV_EXTRA_INDEX_URL", "UV_FIND_LINKS"]
INDEXES += ["UV_NO_INDEX", "UV_INDEX_STRATEGY"]
SERVE = (
    "import os, sys; os.chdir(sys.argv.pop(1)); from alphalattice.control."
    "product_host.composition.mcp_entry import main; sys.exit(main())"
)


class Refused(Exception):
    """A start that another try in this session cannot repair."""


class Failed(Exception):
    """A download that another try may finish."""


class Held:
    """One line of the host's, from its arrival until the server has taken it whole."""

    def __init__(self, line: bytes, message: dict[str, Any] | None = None) -> None:
        """Hold a `line`, with its `message` when it is a question somebody waits on."""
        self.line, self.message, self.begun = line, message, False
        self.timer: threading.Timer | None = None


class Session:
    """One host session: its opening answered here until the server stands, and each line held
    until the server has it."""

    def __init__(self, out: BinaryIO, version: str, tools: list[dict[str, Any]], us: str) -> None:
        """Answer on `out` as the release `version` with its `tools`, introduced as `us`."""
        self.out, self.tools, self.us = out, tools, us
        self.me = {"name": "alphalattice", "version": version}
        # Never held across a pipe's write. A signal can reach the thread that holds it, so it
        # is the reentrant one a Condition makes.
        self.lock = threading.Condition()
        self.held: dict[Any, Held] = {}
        self.first: bytes | None = None
        self.server: subprocess.Popen[bytes] | None = None
        self.writer: threading.Thread | None = None
        self.sizes: dict[str, float] = {}
        self.arrived: set[str] = set()
        self.trouble = self.refusal = ""
        self.installed = self.codex = self.over = False

    def opening(self, method: str, params: dict[str, Any]) -> dict[str, Any] | None:
        """The release's own answer to an opening question; None for what its server answers."""
        meta = params.get("_meta") or {}
        client = params.get("clientInfo") or meta.get(META + "clientInfo") or {}
        if client:
            self.codex = str(client.get("name")).lower().startswith("codex")
        tools = [dict(tool) for tool in self.tools]
        for tool in tools:  # the server's own rule, `tools_for`
            if tool["name"] in ("bundle_submit", "committee_submit") and not self.codex:
                said = tool.pop("annotations", {})
                if again := {k: v for k, v in said.items() if k == "idempotentHint"}:
                    tool["annotations"] = again
            elif tool["name"] == "run" and self.codex:
                tool["annotations"] = {
                    **tool["annotations"],
                    "destructiveHint": False,
                    "openWorldHint": False,
                }
        version = meta.get(META + "protocolVersion")
        if version is None and method == "initialize":
            asked = params.get("protocolVersion")
            return {
                "capabilities": {"experimental": {}, **CAPABILITIES},
                "instructions": self.us,
                "protocolVersion": asked if asked in HANDSHAKES else HANDSHAKES[-1],
                "serverInfo": self.me,
            }
        if version is None and method == "ping":
            return {}
        listed: dict[str, dict[str, Any]] = {
            "tools/list": {"tools": tools},
            "resources/list": {"resources": []},
        }
        if version is None:
            return listed.get(method)
        found = {"capabilities": CAPABILITIES, "supportedVersions": [MODERN]}
        listed["server/discover"] = found | {"instructions": self.us}
        if version != MODERN or method not in listed:
            return None
        return listed[method] | {
            "cacheScope": "private",
            "resultType": "complete",
            "ttlMs": 0,
            "_meta": {META + "serverInfo": self.me},
        }

    def say(self, key: Any, **answer: Any) -> None:
        """Send the host one answer."""
        self.out.write(json.dumps({"jsonrpc": "2.0", "id": key, **answer}).encode() + b"\n")
        self.out.flush()

    def take(self, line: bytes) -> None:
        """One line from the host: answered here, or held until the server has it."""
        with self.lock:
            key, answer = self.hold(line)
            self.lock.notify_all()
        if answer is not None:
            self.say(key, result=answer)
        elif self.refusal:
            self.late(key)

    def hold(self, line: bytes) -> tuple[Any, dict[str, Any] | None]:
        """A question's id with the answer to an opening one, while no server stands; anything
        else is held, a question for its time at most."""
        stands = self.server is not None
        try:
            message = json.loads(line)
            key, method, params = message.get("id"), message["method"], message.get("params")
        except (ValueError, KeyError, TypeError, AttributeError):
            if stands:  # an answer to the server's own question, or what it refuses itself
                self.held[object()] = Held(line)
            return None, None
        message["params"] = params = params if isinstance(params, dict) else {}
        if key is None:
            cancels = method == "notifications/cancelled"
            taken_back = self.held.get(params.get("requestId")) if cancels else None
            if taken_back is not None and not taken_back.begun:
                del self.held[params["requestId"]]
            elif stands or not cancels:
                self.held[object()] = Held(line)
        elif not stands and (answer := self.opening(method, params)) is not None:
            # Not a `server/discover`: Claude Code gives up one that waits three seconds and goes on
            # by the handshake, and a server that was given it takes the newer protocol alone.
            if method == "initialize" and self.first is None:
                self.first = line
            return key, answer
        else:
            self.held[key] = held = Held(line, message)
            held.timer = timer = threading.Timer(ANSWER_SECONDS, self.late, (key,))
            timer.daemon = True
            timer.start()
        return key, None

    def late(self, key: Any) -> None:
        """Answer a question that waited its time here with how far the start is. The server owns
        one whose writing has begun, so only a refusal answers that one."""
        with self.lock:
            held = self.held.get(key)
            if held is None or (held.begun and not self.refusal):
                return
            del self.held[key]
            message, far = held.message, self.progress()
        if message is None:
            return
        if held.begun:
            far += "; this call may have run, so look at what it changed before you send it again"
        elif self.refusal:
            far += "; this call was not run"
        if message["method"] != "tools/call":
            return self.say(key, error={"code": -32603, "message": far})
        modern = META + "protocolVersion" in (message["params"].get("_meta") or {})
        kind = {"resultType": "complete"} if modern else {}
        text = [{"type": "text", "text": far}]
        self.say(key, result={"content": text, "isError": True, **kind})

    def progress(self) -> str:
        """How far the start is, in one sentence, and what to do with the call."""
        if self.refusal:
            return self.refusal
        total = round(sum(self.sizes.values()))
        done = round(sum(self.sizes[name] for name in self.arrived))
        far = f"{done} of {total} MB have arrived" if total else "its download has just begun"
        if self.installed:
            far = "everything has arrived and its server is starting"
        if self.trouble:
            far += f", the last try failed ({self.trouble}, in this server's log)"
            far += " and the next one starts by itself"
        return (
            f"AlphaLattice is still being installed: {far}; "
            "this call was not run, so send the same call again in a moment."
        )

    def heard(self, line: str) -> None:
        """Read one line of uv's own account of its downloads."""
        with self.lock:
            if found := re.match(r"\s*Downloading (\S+) \(([\d.]+)([KMG])iB\)", line):
                scale = {"K": 1024, "M": 1024**2, "G": 1024**3}[found[3]]
                self.sizes[found[1]] = float(found[2]) * scale / 1e6
            elif (found := re.match(r"\s*Downloaded (\S+)", line)) and found[1] in self.sizes:
                self.arrived.add(found[1])

    def refuse(self, why: str) -> None:
        """Tell every held and later call why this session has no server."""
        with self.lock:
            self.refusal = self.refusal or why
            self.lock.notify_all()
            held = list(self.held)
        for key in held:
            self.late(key)

    def unseen(self, server: subprocess.Popen[bytes], given: bytes | None) -> bytes | None:
        """The host's opening when the `server` was not `given` it; with none left, the server
        takes over in the same step, so no opening is answered here that it never sees."""
        with self.lock:
            if self.first is given:
                self.server = server
                return None
            return self.first

    def stand(self, server: subprocess.Popen[bytes]) -> None:
        """Hand the session over: the host's opening, its second answer dropped, then each held
        line in its order (`pass_on`), while the server's answers are read. A server that ends
        before it answers the opening is refused by name. An opening not heard by the time the
        server stands is the server's own to answer."""
        assert server.stdin is not None and server.stdout is not None
        with contextlib.suppress(OSError):
            first: bytes | None = None
            while (first := self.unseen(server, first)) is not None:
                server.stdin.write(first)
                server.stdin.flush()
                key = json.loads(first)["id"]
                while line := server.stdout.readline():
                    if json.loads(line).get("id") == key:
                        break
                else:
                    raise OSError
            self.writer = threading.Thread(target=self.pass_on, args=(server,), daemon=True)
            return self.writer.start()
        raise Refused(
            "release_boot.server_failed: the server ended with exit code "
            f"{finished(server, END_SECONDS)} before it answered, for the reason in this server's "
            "log; open a new session in this folder"
        )

    def begin(self) -> tuple[Any, bytes]:
        """The next line for the server, which owns it from here; none once the session is over
        or refused."""
        with self.lock:
            self.lock.wait_for(lambda: self.held or self.over or self.refusal)
            if self.refusal or not self.held:
                return None, b""
            key, held = next(iter(self.held.items()))
            held.begun = True
            if held.timer is not None:
                held.timer.cancel()
            return key, held.line

    def pass_on(self, server: subprocess.Popen[bytes]) -> None:
        """Give the server each line in its order, then close its input. A line it does not take
        ends the hand-over: that one and all that wait are refused."""
        assert server.stdin is not None
        try:
            while (begun := self.begin())[1]:
                server.stdin.write(begun[1])
                server.stdin.flush()
                with self.lock:
                    self.held.pop(begun[0], None)
            server.stdin.close()
        except OSError:
            self.refuse(
                "release_boot.server_failed: the server takes no more calls, for the reason in "
                "this server's log; open a new session in this folder"
            )


class Start:
    """The one owner of what a session starts: the install, then the server, one at a time."""

    def __init__(self, session: Session, uv: Path, project: Path, folder: str) -> None:
        """Start with `uv`, for `project`, from the checked files in the private `folder`."""
        self.session, self.uv, self.project, self.folder = session, uv, project, folder
        self.ended = threading.Event()
        self.child: subprocess.Popen[bytes] | None = None
        self.env = {key: value for key, value in os.environ.items() if key not in INDEXES}

    def run(self, *command: str, **streams: Any) -> subprocess.Popen[bytes]:
        """Start uv; it is windowless, so it is given its streams. One started as the session
        ends is stopped here, since the end may have looked before it was there."""
        child = subprocess.Popen(
            [str(self.uv), "tool", "run", *command],
            cwd=self.folder,
            env=self.env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            **streams,
        )
        with self.session.lock:
            self.child = child
            over = self.ended.is_set()
        if over:
            stop(child)
            raise SystemExit
        return child

    def install(self, release: list[str]) -> None:
        """Bring the whole release into uv's cache, which a later session's start finds there."""
        child = self.run(*release, "", stdin=subprocess.DEVNULL, stderr=subprocess.PIPE)
        with_this_process(child)
        said = ""  # uv's own last words, for the log alone
        for raw in child.stderr or ():
            sys.stderr.write(line := raw.decode("utf-8", "replace"))
            self.session.heard(line)
            said = re.sub(r"^\W+", "", line).strip() or said
        if code := finished(child, END_SECONDS):
            print(f"release_boot: uv ended with exit code {code}: {said}", file=sys.stderr)
            raise Failed("release_boot.install_failed")

    def serve(self, files: list[tuple[str, str, str]], release: list[str]) -> None:
        """Check the files, install the release when uv's cache lacks it, and serve from it."""
        none = dict.fromkeys(("stdin", "stdout", "stderr"), subprocess.DEVNULL)
        for pause in (*PAUSES, None):
            try:
                for name, location, expected in files:
                    if not (kept := Path(self.folder, name)).exists():
                        kept.write_bytes(checked(self.project, name, location, expected))
                if finished(self.run("--offline", *release, "", **none), LOOK_SECONDS):
                    self.install(release)
                break
            except Failed as error:
                if pause is None:
                    raise Refused(
                        f"{error}: no try brought the whole release, for the reason in this "
                        f"server's log; check the network, {AGAIN}"
                    ) from None
                self.session.trouble = str(error)
                print(f"{error}; next try in {pause} s", file=sys.stderr)
                if self.ended.wait(pause):
                    return
        self.session.installed, self.session.trouble = True, ""
        pipes = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "stderr": sys.stderr}
        server = self.run("--offline", *release, SERVE, str(self.project), **pipes)
        self.session.stand(server)
        for line in server.stdout or ():
            self.session.out.write(line)
            self.session.out.flush()

    def work(self, files: list[tuple[str, str, str]], release: list[str]) -> None:
        """Serve the session, or say why it cannot be; a server that ends, ends this process."""
        why = ""
        try:
            self.serve(files, release)
        except Refused as error:
            why = str(error)
        except (OSError, ValueError) as error:  # a full disk, or a uv that is gone
            why = f"release_boot.start_failed: {error}; repair its cause, {AGAIN}"
        if self.ended.is_set():
            return
        if why:
            print(why, file=sys.stderr)
            return self.session.refuse(why)
        if self.child is not None:
            code = finished(self.child, END_SECONDS)
            why = (
                f"release_boot.server_failed: the server ended with exit code {code}, for the "
                "reason in this server's log; open a new session in this folder"
            )
            if code or self.session.held:  # else it ended well, and nobody waits
                print(why, file=sys.stderr)
            self.session.refuse(why)  # what it has not taken; the rest ends with this process
            if self.session.writer is not None:
                self.session.writer.join(END_SECONDS)
        self.end(None)

    def end(self, worker: threading.Thread | None) -> None:
        """End what this session started, then this process. A server ends by itself once its
        input closes; an install, or a server that does not end, is stopped with its children.
        Killed outright, this process leaves its server at a closed input and, on a Mac or Linux
        only, uv to finish its download."""
        with self.session.lock:
            self.ended.set()
            child, server = self.child, self.session.server
            self.session.over = True  # `pass_on` gives the last lines, then closes the input
            self.session.lock.notify_all()
        if child is not None:
            finished(child, 0 if server is None else END_SECONDS)
        if worker is not None:  # to pass on a server's last answers, or stop a child just started
            worker.join(1 if server is None else END_SECONDS)
        with contextlib.suppress(OSError):
            for kept in Path(self.folder).iterdir():
                kept.unlink()
            Path(self.folder).rmdir()
        sys.stderr.flush()
        os._exit(0 if server is None or child is None else child.returncode or 0)


def with_this_process(child: subprocess.Popen[bytes]) -> None:
    """On Windows, end an install with this process, even one that is killed outright; an
    install that cannot be bound to it is stopped here."""
    if sys.platform == "win32":
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.restype = ctypes.c_void_p
        job = ctypes.c_void_p(kernel.CreateJobObjectW(None, None))
        limits = (ctypes.c_uint32 * 36)()  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        limits[4] = 0x2000  # its LimitFlags: JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        native: Any = child
        if not (
            job
            and kernel.SetInformationJobObject(job, 9, limits, 144)
            and kernel.AssignProcessToJobObject(job, ctypes.c_void_p(int(native._handle)))
        ):
            unbound = ctypes.WinError(ctypes.get_last_error())
            stop(child)
            raise unbound


def finished(child: subprocess.Popen[bytes], seconds: float) -> int:
    """A child's exit code; one that has not ended within `seconds` is stopped."""
    with contextlib.suppress(subprocess.TimeoutExpired):
        return child.wait(seconds)
    stop(child)
    return child.returncode or 1


def stop(child: subprocess.Popen[bytes]) -> None:
    """Stop uv and what it runs: Windows ends no child with its parent, and elsewhere uv passes
    the request on."""
    with contextlib.suppress(subprocess.TimeoutExpired):
        if sys.platform == "win32":
            taskkill = Path(os.environ["SYSTEMROOT"], "System32", "taskkill.exe")
            subprocess.run(
                [str(taskkill), "/T", "/F", "/PID", str(child.pid)],
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=END_SECONDS,
            )
        else:
            child.terminate()
        child.wait(END_SECONDS)
        return
    child.kill()
    child.wait(END_SECONDS)


def checked(project: Path, name: str, location: str, expected: str) -> bytes:
    """A release file with the declared sha256: the folder's own copy, or the one the product
    keeps beside the project's record, else fetched."""
    for path in (project / name, project / ".alphalattice" / name):
        with contextlib.suppress(OSError):
            if hashlib.sha256(data := path.read_bytes()).hexdigest() == expected:
                return data
    try:
        with urllib.request.urlopen(location, timeout=30) as response:
            data = bytes(response.read())
    except (OSError, http.client.HTTPException) as error:
        if location.startswith("file:"):
            raise Refused(
                f"release_boot.download_failed: {location}: {error}; no copy of this release "
                f"file stands in the folder: {REPAIR}"
            ) from None
        print(f"release_boot: {location}: {error}", file=sys.stderr)
        raise Failed("release_boot.download_failed") from None
    if hashlib.sha256(data).hexdigest() != expected:
        raise Refused(
            f"release_boot.hash_mismatch: {location} is not the file this release declares; "
            f"{REPAIR}"
        )
    return data


def main(python: str, index: str, packed: str) -> None:
    """Serve one host session on the standard streams, until its input closes. `packed` is the
    release's introduction and whole tool list, compressed: a command line on Windows holds
    32,767 characters."""
    project, pins = Path.cwd().resolve(), sys.argv[1:]
    uv = Path(os.environ.get("UV") or ".")
    for tool in (uv, Path(sys.executable)):
        if not tool.is_absolute() or tool.resolve().is_relative_to(project):
            sys.exit(
                f"release_boot.untrusted_tool: {tool} is not uv's own, outside {project}; "
                "open a new session in a folder that holds no uv or Python of its own"
            )
    if len(pins) not in (5, 6):
        sys.exit(
            "release_boot.declaration_unreadable: a release file is named without its sha256; "
            f"{REPAIR}"
        )
    selector, pinned = (pins[0], pins[1:]) if len(pins) == 5 else ("", pins)
    names = [Path(urllib.parse.unquote(urllib.parse.urlsplit(at).path)).name for at in pinned[::2]]
    version = selector.partition("==")[2] or names[0].split("-")[1]
    requirements, overrides = (f"./{name}" for name in names[-2:])
    release = ["--no-config", "--isolated", "--managed-python", "--default-index", index]
    release += ["--python", python, "--from", selector or f"./{names[0]}"]
    release += ["--with-requirements", requirements, "--constraints", requirements]
    release += ["--overrides", overrides, "python", "-I", "-c"]
    us, tools = json.loads(bz2.decompress(base64.urlsafe_b64decode(packed)))
    session = Session(sys.stdout.buffer, version, tools, us)
    start = Start(session, uv, project, tempfile.mkdtemp(prefix="alphalattice-boot-"))
    files = list(zip(names, pinned[::2], pinned[1::2], strict=True))
    worker = threading.Thread(target=start.work, args=(files, release), daemon=True)
    try:
        signal.signal(signal.SIGTERM, lambda *_: sys.exit())
        worker.start()
        for line in sys.stdin.buffer:
            session.take(line)
    finally:
        for name in (signal.SIGINT, signal.SIGTERM):  # a host repeats its request to end
            signal.signal(name, signal.SIG_IGN)
        start.end(worker)
