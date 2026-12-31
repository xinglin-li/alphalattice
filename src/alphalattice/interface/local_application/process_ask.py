"""Ask the app to review a command that could end the workspace's running Host."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from queue import Empty, Queue
from threading import Thread

if __package__:
    from collections.abc import Callable
    from typing import Any

PRODUCT = Path(__file__).parent.parent.parent


def _bundled_symbols(relative: str) -> dict[str, Any]:
    """Load one fixed plugin source without importing another installation."""
    path = PRODUCT / relative
    symbols: dict[str, Any] = {"__file__": str(path), "__name__": path.stem}
    exec(compile(path.read_bytes(), str(path), "exec"), symbols)
    return symbols


if __package__:
    from alphalattice.capabilities.domain_contracts.process_commands import ends_by_selection
    from alphalattice.kernel.config import data_root
    from alphalattice.kernel.door import CLI_OPERATION, OPERATIONS_PATH
    from alphalattice.kernel.identity import blake3_from_filename
else:  # Standalone plugin hooks leave Python site startup disabled.
    ends_by_selection = _bundled_symbols("capabilities/domain_contracts/process_commands.py")[
        "ends_by_selection"
    ]

QUESTION = (
    "This command can end programs matching a name or pattern, including AlphaLattice's "
    "service and its running work, as well as other programs of yours."
)
PROBE_SECONDS = 0.012
ANSWER_SECONDS = 0.8
INPUT_BYTES = 131072
_HEADER = re.compile(r"[a-zA-Z0-9_:-]{16,128}")
_PORT = re.compile(r"http://127\.0\.0\.1:([0-9]{1,5})/?")


def _data_root(workspace: Path) -> Path:
    manifest = workspace / "research-workspace.json"
    if manifest.is_file():
        with manifest.open("rb") as stream:
            named = json.loads(stream.read(65536)).get("data_root")
        if isinstance(named, str) and Path(named).is_absolute() and Path(named).is_dir():
            return Path(named)
    if not __package__:
        return Path(_bundled_symbols("kernel/config/data_paths.py")["ambient_data_root"]())
    return data_root()


def _confirms(port: int, key: str, token: str, instance: str) -> bool:
    """The CLI's passive authenticated probe, without importing the CLI or starting a Host."""
    import socket  # lazy: only a named endpoint needs a connection

    if __package__:
        operation, target = CLI_OPERATION, OPERATIONS_PATH
    else:
        wire = _bundled_symbols("kernel/door/client_names.py")
        operation, target = wire["CLI_OPERATION"], wire["OPERATIONS_PATH"]

    payload = json.dumps({"operation": operation}).encode("ascii")
    header = (
        f"POST {target} HTTP/1.0\r\nHost: 127.0.0.1\r\n"
        f"Content-Type: application/json\r\nContent-Length: {len(payload)}\r\n"
        f"X-Alphalattice-Workspace: {key}\r\nX-Alphalattice-Instance: {instance}\r\n"
        f"X-Alphalattice-Client: {token}\r\nConnection: close\r\n\r\n"
    ).encode("ascii")
    # This folder's record supplies every credential. A false reply can only add a confirmation.
    with socket.create_connection(("127.0.0.1", port), timeout=PROBE_SECONDS) as connection:
        connection.sendall(header + payload)
        with connection.makefile("rb") as reply:
            response = reply.read(4097)
    head, _, body = response.partition(b"\r\n\r\n")
    return (
        len(response) <= 4096
        and head.split(maxsplit=2)[1:2] == [b"200"]
        and (json.loads(body) == {"cli": "local"})
    )


def _host_runs(workspace: Path) -> bool:
    workspace = workspace.resolve()
    endpoints = _data_root(workspace) / "machine" / "host-endpoints"
    if not endpoints.is_dir():
        return False
    with os.scandir(endpoints) as entries:
        paths = [
            Path(entry.path)
            for entry in entries
            if entry.name.startswith("blake3-")
            and entry.name.endswith(".json")
            and entry.is_file(follow_symlinks=False)
        ]
    for entry in paths:
        with entry.open("rb") as stream:
            record = json.loads(stream.read(4096))
        if Path(record.get("workspace", "")) != workspace:
            continue
        if __package__:
            key = blake3_from_filename(entry.stem)
        else:
            decode = _bundled_symbols("kernel/identity/_digest_tags.py")["blake3_from_filename"]
            key = decode(entry.stem)
        if key is None:
            raise ValueError("unreadable Host connection key")
        port = _PORT.fullmatch(record.get("url", ""))
        token, instance = record.get("token", ""), record.get("instance", "")
        if port is None or not _HEADER.fullmatch(token) or not _HEADER.fullmatch(instance):
            raise ValueError("unreadable Host connection")
        try:
            return _confirms(int(port[1]), key, token, instance)
        except ConnectionRefusedError:
            return False
    return False


def decision(
    event: dict[str, Any], *, host_runs: Callable[[Path], bool] = _host_runs
) -> dict[str, Any]:
    """Return the app's own request for confirmation, or take no part in its decision."""
    if event.get("tool_name") not in {"Bash", "PowerShell"}:
        return {}
    inputs = event.get("tool_input") or {}
    command = inputs.get("command")
    if not isinstance(command, str) or not ends_by_selection(command):
        return {}
    folder = inputs.get("cwd") or inputs.get("workingDirectory") or event.get("cwd")
    if not isinstance(folder, str):
        return {}
    workspace = Path(folder)
    if not workspace.is_absolute() or not host_runs(workspace):
        return {}
    ask = {"permissionDecision": "ask", "permissionDecisionReason": QUESTION}
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", **ask}}


def _answer(reply: Queue[tuple[dict[str, Any], str | None]]) -> None:
    """Read the hook pipe without a buffered stdin lock that could outlive the deadline."""
    data = bytearray()
    try:
        descriptor = sys.stdin.fileno()
        while len(data) <= INPUT_BYTES:
            piece = os.read(descriptor, INPUT_BYTES + 1 - len(data))
            if not piece:
                reply.put((decision(json.loads(data)), None))
                return
            data.extend(piece)
        raise ValueError("hook input is too large")
    except Exception as error:
        reply.put(({}, type(error).__name__))


def main() -> int:
    """Bound the input read and local probe together, and leave any failure to the app."""
    reply: Queue[tuple[dict[str, Any], str | None]] = Queue(maxsize=1)
    Thread(target=_answer, args=(reply,), daemon=True).start()
    try:
        answer, error = reply.get(timeout=ANSWER_SECONDS)
    except Empty:
        answer, error = {}, "TimeoutError"
    if error is not None:
        sys.stderr.write(f"alphalattice.process_ask.unavailable: {error}\n")  # noqa: TID251
    sys.stdout.write(json.dumps(answer) + "\n")  # noqa: TID251  # native hook response
    return 0


if __name__ == "__main__":
    sys.exit(main())
