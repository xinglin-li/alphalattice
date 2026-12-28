"""`alphalattice script run FILE`: a file of an agent's own, run by this installation's Python.

The file runs as a child of this command, in its shell and never in the Host, and ends with it
(`kernel.execution.spawn`). What it prints goes through as it is printed; the Host is told of the
file before its first line and of its print after its last. The command's own answer goes to
standard error, so standard output is the file's."""

from __future__ import annotations

import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any, Final

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.foundation.data_layer.admit import lines_without_secrets, without_secrets
from alphalattice.interface.local_application import cli_invocation
from alphalattice.interface.local_application.cli_contract import (
    EXIT_CODES,
    SCRIPT_PATH,
    SCRIPT_WORKSPACE,
    Outcome,
    answer_json,
    envelope,
    refusal_words,
    worded,
)
from alphalattice.interface.local_application.cli_refused import refused
from alphalattice.interface.local_application.client import LocalResearchClientError, attached
from alphalattice.kernel.config import current as process_config
from alphalattice.kernel.execution import execution_port

KEPT: Final = 64 * 1024
"""How many bytes of a text are kept: past it the first half and the last."""
_START_SECONDS: Final = 60.0
_LOOK_SECONDS: Final = 0.5


class _Kept:
    """The first and last parts of a stream of bytes, with how much was left out between."""

    def __init__(self) -> None:
        self.first, self.last, self.left_out = bytearray(), bytearray(), 0
        self._lock = threading.Lock()

    def add(self, data: bytes) -> None:
        with self._lock:
            room = KEPT // 2 - len(self.first)
            self.first += data[:room] if room > 0 else b""
            self.last += data[max(room, 0) :]
            if (over := len(self.last) - KEPT // 2) > 0:
                self.left_out += over
                del self.last[:over]

    def text(self) -> str:
        """The text; where it was cut, a line says how much is missing between its two parts."""
        if not self.left_out:
            return bytes(self.first + self.last).decode()
        # a cut may stand inside a character
        first, last = (bytes(part).decode(errors="ignore") for part in (self.first, self.last))
        return f"{first}\n[{self.left_out:,} bytes left out]\n{last}"


def _cut(text: bytes) -> str:
    """A file's text as it is kept: its credentials go before it is cut, so no cut halves one."""
    kept = _Kept()
    kept.add(without_secrets(text.decode("utf-8", "replace")).encode())
    return kept.text()


def run(file: Path, arguments: Sequence[str], workspace: Path, timeout: float) -> int:
    """Run the file to its end and give its exit code: 0, or 2 for a file that failed."""
    started = time.perf_counter()
    host = attached(workspace, timeout=timeout)
    path = (cli_invocation.cwd() / file).resolve()
    try:
        text = path.read_bytes()
    except OSError as error:
        raise LocalResearchClientError("script.file_unreadable") from error
    begun = host.request_at(SCRIPT_PATH, {"name": path.name, "text": _cut(text)})
    if refused(begun):
        return _said(begun, "REFUSED", started)
    printed = _Kept()
    code = _child([sys.executable, str(path), *arguments], workspace, printed)
    ended = host.request_at(SCRIPT_PATH, {"exit_code": code, "printed": printed.text()})
    body: dict[str, Any] = {"file": str(path), "exit_code": code}
    if code:
        words = {k: worded(v) for k, v in refusal_words("script.failed").items()}
        body |= {"status": "REFUSED", "failure_code": "script.failed"} | words
    elif refused(ended):  # the file ran to its end and nothing kept says so
        body |= ended
    return _said(body, "REFUSED" if refused(body) else "OK", started)


def _said(body: dict[str, Any], outcome: Outcome, started: float) -> int:
    """Say the command's own answer beside what the file printed; the command's exit code."""
    answer = envelope(
        operation="SCRIPT_RUN",
        outcome=outcome,
        body=body,
        elapsed_seconds=time.perf_counter() - started,
    )
    cli_invocation.cli_print(answer_json(answer), file=cli_invocation.stream(error=True))
    return EXIT_CODES[outcome]


def _child(command: list[str], workspace: Path, printed: _Kept) -> int:
    """Run the child with its output passed on and kept; its exit code. Any end of this command
    takes the child's whole tree with it."""
    env = process_config().child_environment() | dict(cli_invocation.environment())
    env |= {
        SCRIPT_WORKSPACE: str(workspace.resolve()),
        "PYTHONUTF8": "1",
        "PYTHONUNBUFFERED": "1",
    }
    streams = cli_invocation.stream(), cli_invocation.stream(error=True)
    with closing(execution_port().open_threads("agent-script", workers=len(streams))) as threads:
        with (
            _stopped_by_signals(),
            spawn.InteractiveSession(
                timeout=_START_SECONDS, stop_scope="tree", process_kind="agent_script"
            ) as session,
        ):
            pipe = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
            child = session.start(command, env=env, stdin=subprocess.DEVNULL, **pipe)
            session.rest()  # a script runs as long as it needs, as in its agent's own shell
            heard = [
                threads.submit(_pass_on, source, to, printed)
                for source, to in zip((child.stdout, child.stderr), streams, strict=True)
            ]
            while (code := _ended(child)) is None:
                session.check()
        # what it left running has ended with it, and so have its streams
        for one in heard:
            one.result(timeout=_START_SECONDS)
    return code


def _ended(child: subprocess.Popen[bytes]) -> int | None:
    """The child's exit code, None while it runs on: a short wait, so a stop is heard in it."""
    try:
        return child.wait(timeout=_LOOK_SECONDS)
    except subprocess.TimeoutExpired:
        return None


def _pass_on(source: Any, stream: Any, printed: _Kept) -> None:
    """Pass a stream on as it was printed, and keep it with its credentials out."""

    def passed() -> Iterator[str]:
        to = stream.buffer
        for line in iter(source.readline, b""):  # whole lines, so the two streams never cut one
            if to is not None and not _written(to, line):
                to = None  # its reader has gone; the file still runs and is still kept
            yield line.decode("utf-8", "replace")

    for line in lines_without_secrets(passed()):
        printed.add(line.encode())


def _written(to: Any, line: bytes) -> bool:
    try:
        to.write(line)
        to.flush()
    except OSError:
        return False
    return True


@contextmanager
def _stopped_by_signals() -> Iterator[None]:
    """Turn a shell's request to stop into this command's own end, so its child is stopped too."""

    def stop(number: int, _frame: object) -> None:
        raise SystemExit(128 + number)

    named = [getattr(signal, one, None) for one in ("SIGTERM", "SIGHUP", "SIGBREAK")]
    before = {one: signal.signal(one, stop) for one in named if one is not None}
    try:
        yield
    finally:
        for one, handler in before.items():
            signal.signal(one, handler)


__all__ = ["KEPT", "run"]
