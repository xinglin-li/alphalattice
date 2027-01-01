"""Caller presentation and captured streams for an admitted one-response CLI invocation."""

from __future__ import annotations

import base64
import builtins
import codecs
import errno
import io
import os
import sys
import tempfile
from collections.abc import Callable, Mapping
from contextlib import suppress
from contextvars import ContextVar
from pathlib import Path
from time import monotonic
from typing import Final, NamedTuple, Self, TextIO

from alphalattice.capabilities.domain_contracts.project_layout import (
    WorkspacePurpose,
)
from alphalattice.capabilities.domain_contracts.project_layout import (
    command_prefix as layout_command_prefix,
)
from alphalattice.interface.local_application.thin_cli import (
    CALL_TERMINAL,
    CLI_ENVIRONMENT,
    CLI_OPERATION,
    pipe_answer_encoding,
    select,
)
from alphalattice.kernel.config import current as process_config

WAIT_SECONDS: Final = 540
"""The longest an app gives one call."""
SHORT_WAIT: Final = 45
"""How long a command that waits does so in a call that gives no deadline: under the minute the
strictest app gives a call."""


class Call(NamedTuple):
    """State specific to the forwarded command, isolated from other requests."""

    cwd: Path
    environment: dict[str, str]
    stdout: TextIO
    stderr: TextIO
    workspace_purpose: WorkspacePurpose | None = None
    whole: list[bytes] | None = None
    """Where a caller that prints no file keeps what `--output` would have saved."""
    wait_until: float | None = None
    """When its waits end, so that what they waited for is still read and sent in time."""
    answer_by: float | None = None
    """When its last request ends, where its caller gave a deadline."""
    typed: bool = False
    """Whether its texts came as values and not in a shell's line: none of them names a file."""

    def within(self, deadline: float | None, arrived: float) -> Self:
        """This command as a call that `arrived` then and gives it `deadline` seconds."""
        if deadline is None:
            return self._replace(wait_until=arrived + SHORT_WAIT)
        return self._replace(
            wait_until=arrived + deadline * 0.8, answer_by=arrived + deadline * 0.9
        )


CLI_CALL: ContextVar[Call | None] = ContextVar("cli_invocation", default=None)


def typed() -> bool:
    """Whether this command's texts are a tool call's values, of which none names a file."""
    call = CLI_CALL.get()
    return call is not None and call.typed


def closed_output_pipe(error: OSError, output: TextIO) -> bool:
    """Windows may report EINVAL when flushing a pipe whose reader has closed."""
    if isinstance(error, BrokenPipeError):
        return True
    if sys.platform != "win32" or error.errno != errno.EINVAL:
        return False
    import ctypes  # lazy: inspect a Windows pipe handle
    import msvcrt  # lazy: the CRT handle API is Windows-only

    try:
        handle = msvcrt.get_osfhandle(output.fileno())
        return bool(
            ctypes.windll.kernel32.GetFileType(ctypes.c_void_p(handle)) == 3
        )  # FILE_TYPE_PIPE
    except (OSError, ValueError, AttributeError):
        return False


def environment() -> Mapping[str, str]:
    """Read the command's presentation environment."""
    call = CLI_CALL.get()
    return process_config().public if call is None else call.environment


def command_prefix(
    *, portable: bool = False, action: tuple[str, ...] = (), tool: bool = False
) -> tuple[str, ...]:
    """Name the command as the full CLI would in the command's shell: a forwarded command's from
    the settings and directory it carried. A bundled action uses its role's installed tool."""
    call = CLI_CALL.get()
    if call is None or action:
        return layout_command_prefix(portable=portable, action=action, tool=tool)
    return layout_command_prefix(
        portable=portable, environment=call.environment, cwd=call.cwd, tool=tool
    )


def cwd() -> Path:
    """Read the command's own directory without changing the process directory."""
    call = CLI_CALL.get()
    return Path.cwd() if call is None else call.cwd


def typed_folder() -> Path:
    """The command's own directory as its shell names it, before any link on the way is followed:
    a POSIX shell keeps that name in ``PWD``, and the system's own answer has lost it."""
    folder, named = cwd(), environment().get("PWD", "")
    with suppress(OSError):
        if os.name != "nt" and os.path.isabs(named) and os.path.samefile(named, folder):
            return Path(named)
    return folder


def home() -> Path:
    """The home folder of the person whose command this is."""
    named = environment().get("USERPROFILE" if os.name == "nt" else "HOME")
    return Path(named) if named else Path.home()


def unused_answer() -> Path:
    """A file in the command's directory that no answer has taken, for a summary's full answer
    saved with `--output`: `answer.json`, else the first free `answer-N.json`."""
    saved, number = cwd() / "answer.json", 1
    while saved.exists():
        saved, number = saved.with_name(f"answer-{number}.json"), number + 1
    return saved


def time_left(seconds: float, *, waiting: bool = False) -> float:
    """What one request, or a wait, may take: the `seconds` it asks for or usually has, or what is
    left of its call's deadline where that is less. A line typed at a terminal has no deadline."""
    call = CLI_CALL.get()
    ends = None if call is None else call.wait_until if waiting else call.answer_by
    return seconds if ends is None else max(0.0, min(seconds, ends - monotonic()))


def whole_answer() -> list[bytes] | None:
    """Where the current call keeps its command's whole answer; None keeps none."""
    call = CLI_CALL.get()
    return None if call is None else call.whole


def search_path() -> str | None:
    """Read the command's PATH: a forwarded command's caller's; None, this process's own."""
    call = CLI_CALL.get()
    return None if call is None else call.environment.get("PATH")


def temporary() -> Path:
    """Read the command's temporary folder: the one a forwarded command's caller chose."""
    call = CLI_CALL.get()
    folder = None if call is None else call.environment.get("TMPDIR")
    return Path(folder) if folder else Path(tempfile.gettempdir())


def workspace(path: Path | None) -> Path | None:
    """Anchor a forwarded workspace argument in the caller's directory."""
    call = CLI_CALL.get()
    return path if call is None or path is None else call.cwd / path


def stream(file: TextIO | None = None, *, error: bool = False) -> TextIO:
    """Map the two standard output streams to the current call's captures."""
    stdout, stderr = sys.stdout, sys.stderr  # noqa: TID251  # process streams on the full path
    chosen = (stderr if error else stdout) if file is None else file
    call = CLI_CALL.get()
    if call is not None:
        if chosen is stdout:
            return call.stdout
        if chosen is stderr:
            return call.stderr
    return chosen


def utf8_answer_output() -> bool:
    """Use the caller's captured codec, or prepare the local pipe for literal UTF-8."""
    call = CLI_CALL.get()
    if call is not None:
        return call.stdout.encoding == "utf-8"
    output = stream()
    if output is None or output.isatty() or pipe_answer_encoding() != "utf-8":
        return False
    if isinstance(output, io.TextIOWrapper) and codecs.lookup(output.encoding).name != "utf-8":
        output.reconfigure(encoding="utf-8")
    return isinstance(output, io.StringIO) or (
        output.encoding is not None and codecs.lookup(output.encoding).name == "utf-8"
    )


ANSWER_USES_UTF8: ContextVar[Callable[[], bool]] = ContextVar(
    "answer_uses_utf8", default=utf8_answer_output
)
"""The lazy stream check, cached for one CLI invocation."""


def interactive() -> bool:
    """A local terminal can answer a prompt from this invocation."""
    return CLI_CALL.get() is None and sys.stdin.isatty()


def from_terminal() -> bool:
    """Whether the CLI came from an interactive terminal, forwarded or direct."""
    call = CLI_CALL.get()
    return interactive() if call is None else call.environment.get(CALL_TERMINAL) == "1"


def cli_print(
    *values: object,
    sep: str | None = " ",
    end: str | None = "\n",
    file: TextIO | None = None,
    flush: bool = False,
) -> None:
    """Print using the same semantics for process stdout and forwarded bytes."""
    builtins.print(*values, sep=sep, end=end, file=stream(file), flush=flush)


def _styles(value: object) -> list[tuple[str, str]]:
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError("invalid CLI stream descriptions")
    styles = []
    for pair in value:
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or not all(isinstance(item, str) and 0 < len(item) <= 64 for item in pair)
        ):
            raise ValueError("invalid CLI stream description")
        encoding, errors = pair
        codecs.lookup(encoding)
        codecs.lookup_error(errors)
        styles.append((encoding, errors))
    return styles


def _settings(value: object) -> dict[str, str]:
    if not isinstance(value, dict) or value.keys() - set(CLI_ENVIRONMENT):
        raise ValueError("unexpected CLI environment")
    if not all(isinstance(item, str) for item in value.values()):
        raise ValueError("invalid CLI environment")
    return value


def _stdout(buffer: io.BytesIO, style: tuple[str, str]) -> io.TextIOWrapper:
    return io.TextIOWrapper(buffer, encoding=style[0], errors=style[1], write_through=True)


def invoke(
    payload: dict[str, object],
    served_workspace: Path,
    dispatch: Callable[[list[str]], int],
    bound: Callable[[], Path | None],
    *,
    workspace_purpose: WorkspacePurpose | None = None,
) -> dict[str, object]:
    """Admit the same forms as the client, then run the ordinary CLI with local streams; a form
    that names no workspace runs only where its agent session's binding (`bound`) names this
    one."""
    if payload.keys() != {"operation", "argv", "cwd", "stdin", "streams", "environment"}:
        return {"cli": "local"}
    argv, directory = payload["argv"], payload["cwd"]
    if (
        payload["operation"] != CLI_OPERATION
        or payload["stdin"] is not None
        or not isinstance(argv, list)
        or not all(isinstance(value, str) and "\x00" not in value for value in argv)
        or not isinstance(directory, str)
        or "\x00" in directory
    ):
        return {"cli": "local"}
    caller = Path(directory)
    selected = select(argv, caller)
    if not caller.is_absolute() or selected is None:
        return {"cli": "local"}
    if selected.workspace not in {None, served_workspace}:
        return {"cli": "local"}
    try:
        out_style, err_style = _styles(payload["streams"])
        settings = _settings(payload["environment"])
        out_buffer, err_buffer = io.BytesIO(), io.BytesIO()
        stdout, stderr = _stdout(out_buffer, out_style), _stdout(err_buffer, err_style)
    except (LookupError, ValueError):
        return {"cli": "local"}

    with stdout, stderr:
        scope = CLI_CALL.set(Call(caller, settings, stdout, stderr, workspace_purpose))
        try:
            if selected.workspace is None and bound() != served_workspace:
                return {"cli": "local"}
            try:
                code = dispatch(argv)
            except SystemExit as exited:
                if not isinstance(exited.code, int):
                    raise
                code = exited.code
            return {
                "cli": "complete",
                "exit": code,
                "stdout": base64.b64encode(out_buffer.getvalue()).decode("ascii"),
                "stderr": base64.b64encode(err_buffer.getvalue()).decode("ascii"),
            }
        finally:
            CLI_CALL.reset(scope)


class ForwardedCli(NamedTuple):
    """The admitted CLI transport request and the Host workspace it reached."""

    document: dict[str, object]
    workspace: Path
    workspace_purpose: WorkspacePurpose
