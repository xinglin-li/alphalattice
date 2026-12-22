"""Check an installed or editable command on a new workspace, offline and without a checkout cwd."""

from __future__ import annotations

import argparse
import contextlib
import http.cookiejar
import json
import os
import queue
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path

import psutil

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.kernel.config import maintainer_entry

HOST_MODULE = "alphalattice.control.product_host.composition.web_launcher"
"""The module a detached Host runs as (web_launcher._detach's command)."""
RAISED = re.compile(r"([A-Z]\w*(?:Error|Exception|Exit|Interrupt))(?::|$)")
"""An error line's exception name, the one part of a command's stderr a diagnostic keeps."""


def shell_command(
    command: list[str], shell: str | None, *, launcher: str | None = None
) -> list[str]:
    """Start a new unprofiled host shell with no prior variables or activation."""
    if shell == "powershell":
        words = " ".join("'" + part.replace("'", "''") + "'" for part in command)
        invocation = "& " + words
        script = launcher.replace("{launcher}", invocation) if launcher else invocation
        return [
            "powershell.exe",
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            script + "; exit $LASTEXITCODE",
        ]
    if shell == "bash":
        invocation = "exec " + shlex.join(command)
        script = launcher.replace("{launcher}", invocation) if launcher else invocation
        return [git_bash(), "--noprofile", "--norc", "-c", script]
    return command


def git_bash() -> str:
    """The bash that PATH names, as the person's own shell starts it.

    Windows process creation searches System32 before PATH, where WSL's launcher bash.exe would
    stand in for Git Bash; a PATH that still reaches only that launcher is refused by name.
    """
    bash = shutil.which("bash")
    system = Path(os.environ.get("SYSTEMROOT", "C:/Windows")) / "System32"
    if bash is None or Path(bash).parent.resolve() == system.resolve():
        raise SystemExit(
            f"wheel_smoke: no Git Bash on PATH (found {bash or 'none'}); run the bash smoke from "
            "Git Bash, or put Git Bash's bin first on PATH"
        )
    return bash


def outcome(done: subprocess.CompletedProcess[str]) -> tuple[int, str | None, str | None]:
    """What a failed expectation reports of a command: its exit, its answer's failure code and
    the exception its last error line names. Never its output, which can hold a session key."""
    try:
        answer = json.loads(done.stdout)
    except ValueError:
        answer = None
    code = answer.get("failure_code") if isinstance(answer, dict) else None
    lines = done.stderr.strip().splitlines()
    raised = RAISED.match(lines[-1]) if lines else None
    name = raised.group(1) if raised else None
    return done.returncode, code if isinstance(code, str) else None, name


def read_launch(lines: queue.Queue[str | None], *, timeout: float = 60) -> str:
    """Read the launch announcement within one overall wall-time bound."""
    deadline = time.monotonic() + timeout
    last_line = ""
    while time.monotonic() < deadline:
        try:
            line = lines.get(timeout=max(0.001, deadline - time.monotonic()))
        except queue.Empty:
            break
        if line is None:
            raise ValueError(
                f"wheel_smoke.launch_exit: Host ended before its launch URL\n{last_line}"
            )
        last_line = line.rstrip() or last_line
        if line.startswith("Portfolio Research workspace: "):
            launch = line.removeprefix("Portfolio Research workspace: ").strip()
            if launch:
                return launch
    raise ValueError(
        f"wheel_smoke.launch_timeout: Host did not announce a launch URL within {timeout:g} seconds"
    )


def smoke(
    command: list[str],
    *,
    cwd: Path,
    fresh_shell: str | None = None,
    install_environment: dict[str, str] | None = None,
    launch_workspace: str | None = None,
    launcher: str | None = None,
    while_serving: Callable[[], None] | None = None,
) -> dict[str, object]:
    """Exercise help, a fresh-workspace refusal, Host session and served workspace read."""
    environment = {
        **os.environ,
        **(install_environment or {}),
        "ALPHALATTICE_NETWORK_DISABLED": "1",
        "PYTHONPATH": "",
    }
    environment.pop("VIRTUAL_ENV", None)
    environment.pop("CONDA_PREFIX", None)
    with (
        tempfile.TemporaryDirectory(
            prefix="alphalattice-wheel-smoke-", dir=cwd.parent if launch_workspace else None
        ) as temporary,
        spawn.InteractiveSession(timeout=300, stop_scope="tree") as session,
    ):
        workspace = Path(temporary) / "workspace"
        environment["ALPHALATTICE_DATA_ROOT"] = (install_environment or {}).get(
            "ALPHALATTICE_DATA_ROOT", str(Path(temporary) / "data-root")
        )
        prefix = [*command, "--workspace", launch_workspace or str(workspace)]

        def read_help() -> int:
            help_run = spawn.run(
                shell_command([*command, "--help"], fresh_shell, launcher=launcher),
                cwd=cwd,
                env=environment,
                text=True,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=30,
                check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            assert "workspace" in help_run.stdout and "serve" in help_run.stdout
            return help_run.returncode

        def read_without_host() -> tuple[int, str]:
            before = spawn.run(
                shell_command([*prefix, "workspace", "show"], fresh_shell, launcher=launcher),
                cwd=cwd,
                env=environment,
                text=True,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=30,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            response = json.loads(before.stdout)  # nothing is served yet, so its folder is absent
            assert (
                before.returncode == 2
                and response["failure_code"] == "local_client.workspace_absent"
            )
            assert response["detail"] and response["next_action"]
            return before.returncode, response["failure_code"]

        def hosted_workspace(process: psutil.Process, words: list[str]) -> Path | None:
            """The workspace a detached Host's command line names; None for any other process,
            and for one that ended or hides its folder while it is read."""
            if HOST_MODULE not in words or "--workspace" not in words[:-1]:
                return None
            named = Path(words[words.index("--workspace") + 1])
            try:
                return (named if named.is_absolute() else Path(process.cwd()) / named).resolve()
            except psutil.Error:
                return None

        def read_after_stop() -> tuple[int, str]:
            """The stopped workspace's next read starts its Host detached and answers. Where the
            platform refuses a detached Host (a Windows job that denies breakaway), the read
            answers NO_HOST and `serve --detach` names the refusal. Whatever the answers, a Host
            either started is stopped and its process ended before the smoke leaves its root."""

            def line(*words: str, check: bool = False) -> subprocess.CompletedProcess[str]:
                return spawn.run(
                    shell_command([*prefix, *words], fresh_shell, launcher=launcher),
                    cwd=cwd,
                    env=environment,
                    text=True,
                    capture_output=True,
                    stdin=subprocess.DEVNULL,
                    timeout=360,  # a Host start's own ready wait
                    check=check,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )

            unresolved: dict[int, psutil.Process] = {}
            lock = cwd / environment["ALPHALATTICE_DATA_ROOT"] / "machine/host.lock"

            def lock_pid() -> int | None:
                """Read the last writer named by the smoke's root lock, even after it exits."""
                with contextlib.suppress(OSError), lock.open("rb") as record:
                    if pid := re.match(rb"pid ([1-9][0-9]*),", record.read(128)):
                        return int(pid[1])
                return None

            previous_pid = lock_pid()

            def owned_hosts() -> list[psutil.Process]:
                """The detached Hosts serving this workspace, found by their command line, so
                on whatever data root a launcher sets and whatever they answer. Keep a PID
                in the smoke's working directory when its command line cannot be read."""
                target = (cwd / (launch_workspace or ".")).resolve()
                hosts = []
                for process in psutil.process_iter():
                    if process.pid == os.getpid():
                        continue
                    words = spawn.process_fields(process, ("cmdline",))["cmdline"]
                    if words is None:
                        directory = spawn.process_fields(process, ("cwd",))["cwd"]
                        if directory and Path(directory).resolve() == cwd.resolve():
                            unresolved[process.pid] = process
                        continue
                    unresolved.pop(process.pid, None)
                    if hosted_workspace(process, words) == target:
                        hosts.append(process)
                return hosts

            def stop_detached(observed_host: bool) -> None:
                """Stop each detached Host the reads started and wait for its process to end:
                `host stop` answers before the Host joins its workers and releases the
                workspace. A stop that finds no Host can follow an already-ended read only
                when the smoke's lock identifies a new PID and that PID is gone. A Host the
                stop itself started is waited for as well, and every survivor is ended."""
                hosts = owned_hosts()
                if not hosts and not unresolved and not observed_host:
                    return
                had_process = bool(hosts or unresolved)
                try:
                    stopped = line("host", "stop")
                    refusal = None if stopped.returncode == 0 else outcome(stopped)
                except (OSError, subprocess.SubprocessError) as error:
                    refusal = repr(error)
                _, running = psutil.wait_procs([*hosts, *unresolved.values()], timeout=120)
                alive = [process for process in hosts if process in running]
                started = [process for process in owned_hosts() if process not in alive]
                _, late = psutil.wait_procs(started, timeout=120)
                survivors = [*alive, *late]
                for process in survivors:
                    process.terminate()
                psutil.wait_procs(survivors, timeout=30)
                left = owned_hosts()
                for process in left:
                    process.kill()
                psutil.wait_procs(left, timeout=30)
                unread = [process.pid for process in unresolved.values() if process.is_running()]
                ended = False
                if (
                    observed_host
                    and previous_pid is not None
                    and isinstance(refusal, tuple)
                    and refusal[:2] == (4, "local_client.service_not_running")
                ):
                    pid = lock_pid()
                    ended = pid is not None and pid != previous_pid and not psutil.pid_exists(pid)
                assert (not observed_host or had_process or ended) and not unread, (
                    "wheel_smoke.detached_identity_unproved",
                    unread,
                )
                assert (refusal is None or ended) and not survivors and not left, (
                    refusal,
                    [process.pid for process in survivors],
                    [process.pid for process in left],
                )

            observed_host = False
            try:
                read = line("workspace", "show")
                observed_host = read.returncode == 0
                answer = json.loads(read.stdout)
                if read.returncode == 0:
                    assert answer["outcome"] == "OK"
                    return read.returncode, answer["outcome"]
                assert read.returncode == 4
                assert answer["failure_code"] == "local_client.service_not_running"
                detached = line("serve", "--detach", "--no-browser")
                code = "local_web.detached_breakaway_denied"
                said = detached.stdout + detached.stderr
                assert detached.returncode == 2 and code in said, outcome(detached)
                return read.returncode, code
            finally:
                stop_detached(observed_host)

        if not launch_workspace:
            refusal_exit, refusal_code = read_without_host()
        start = [*prefix, "serve", "--no-browser", "--stop-on-stdin"]
        process = session.start(
            shell_command(start, fresh_shell, launcher=launcher) if launcher else start,
            cwd=cwd,
            env=environment,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        lines: queue.Queue[str | None] = queue.Queue()

        def collect() -> None:
            assert process.stdout is not None
            for line in process.stdout:
                lines.put(line)
            lines.put(None)

        reader = threading.Thread(target=collect, daemon=True)
        reader.start()
        try:
            launch = read_launch(lines, timeout=240) if launch_workspace else read_launch(lines)
            cookies = http.cookiejar.CookieJar()
            opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(cookies)
            )
            with opener.open(launch, timeout=20) as opened:
                assert opened.status == 200
            address = urllib.parse.urlsplit(launch)
            base = f"{address.scheme}://{address.netloc}"
            with opener.open(base + "/api/session", timeout=20) as session_response:
                assert session_response.status == 200
                payload = json.loads(session_response.read())
                assert isinstance(payload, dict) and payload
            shown = spawn.run(
                shell_command([*prefix, "workspace", "show"], fresh_shell, launcher=launcher),
                cwd=cwd,
                env=environment,
                text=True,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=30,
                check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            answer = json.loads(shown.stdout)
            assert answer["outcome"] == "OK"
            if while_serving:
                while_serving()
        finally:
            assert process.stdin is not None
            with contextlib.suppress(OSError):
                session.send("stop\n")
            with contextlib.suppress(OSError):
                session.close_input()
            try:
                exit_code = process.wait(timeout=60)
            except subprocess.TimeoutExpired:
                session.stop()
                raise
            reader.join(timeout=10)
        assert exit_code == 0
        help_exit = read_help()
        if launch_workspace:
            stopped_exit, stopped_answer = read_after_stop()
        return {
            "help_exit": help_exit,
            **(
                {
                    "stopped_workspace_show_exit": stopped_exit,
                    "stopped_workspace_show": stopped_answer,
                }
                if launch_workspace
                else {
                    "fresh_workspace_show_exit": refusal_exit,
                    "fresh_workspace_show": refusal_code,
                }
            ),
            "session_route_status": 200,
            "served_workspace_show_exit": shown.returncode,
            "host_stop_exit": exit_code,
            "network_disabled": True,
            "fresh_shell": fresh_shell,
        }


@maintainer_entry
def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--command", nargs="+", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fresh-shell", choices=["powershell", "bash"])
    args = parser.parse_args()
    try:
        with tempfile.TemporaryDirectory(prefix="alphalattice-outside-checkout-") as directory:
            result = smoke(args.command, cwd=Path(directory), fresh_shell=args.fresh_shell)
    except subprocess.CalledProcessError as error:
        raise SystemExit(
            f"wheel_smoke: {error.cmd} exited {error.returncode}\n"
            f"{error.stdout or ''}{error.stderr or ''}"
        ) from error
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
