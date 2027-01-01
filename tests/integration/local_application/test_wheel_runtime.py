"""The installed leg keeps the checkout's entry, resources, and declared exceptions."""

from __future__ import annotations

import ast
import hashlib
import io
import json
import os
import re
import runpy
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import tomllib
import zipfile
from collections.abc import Callable
from configparser import ConfigParser
from email.parser import BytesParser
from email.policy import default
from hashlib import sha256
from html.parser import HTMLParser
from importlib import metadata as metadata_module
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote, urljoin, urlsplit

import pytest
import yaml
from blake3 import blake3
from markdown_it import MarkdownIt
from scripts.release import install_smoke, release_boot, wheel_build, wheel_smoke
from scripts.release.wheel_build import resource_files, runtime_requirements

from alphalattice.capabilities.domain_contracts import project_layout, runtime_resources, spawn
from alphalattice.capabilities.domain_contracts.waits import WaitTimeout
from alphalattice.control.product_host import serving as web_launcher
from alphalattice.control.product_host.composition import (
    entry,
    evidence_authority_setup,
    retrieval_pack_setup,
)
from alphalattice.foundation.data_layer.chain import digest
from alphalattice.interface.local_application import (
    cli,
    cli_contract,
    cli_invocation,
    client,
    host_lookup,
    native_bridge,
    native_setup,
    request_offers,
    thin_cli,
)
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.interface.local_application.project_instructions import shipped_digests, whose
from alphalattice.kernel.config import DATA_ROOT_ENV, Change, override
from alphalattice.kernel.storage import hold
from tests.portfolio_strategy_lab.cli_support import _agent_project

pytestmark = pytest.mark.usefixtures("native_host_services")

ROOT = Path(__file__).resolve().parents[3]
MANIFEST = ROOT / "config/release/runtime-resources.json"
CODEX_START_WAIT_MS = 180_000
"""How long the shipped Codex settings hold a session's first turn for the server."""
REACHED_BY = (entry,)
"""The console entry the repo-link case runs in a child, imported so a change to it reaches here."""
CHECKOUT_ONLY = {
    "scripts/build_local_web_ui.py",
    "scripts/create_gpu_environment.py",
    "scripts/materialize_claude_host.py",
    "scripts/u0_probe.py:private-harness",
    "model scaffold:adapter-source",
}
SOURCE_HASHES = {
    "scripts/check_alpha_verification_impact.py",
    "scripts/check_playpen.py",
    "scripts/broad_ensemble_research_closure.py",
    "scripts/run_broad_ensemble_live_model_closure.py",
    "scripts/run_heterogeneous_live_score_closure.py",
    "scripts/run_monthly_alpha_refit_research.py",
}


class _DescriptionLinks(HTMLParser):
    """Read the destinations in the rendered package description."""

    def __init__(self, markdown: str) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self.feed(MarkdownIt("commonmark").enable("table").render(markdown))

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if value and (tag, name) in {("a", "href"), ("img", "src"), ("source", "srcset")}:
                self.links.append((name, value))


@pytest.fixture(autouse=True)
def _host_priority_recorded(monkeypatch):
    """An in-process Host lowers its own process as it enters serving; here that process is the
    test runner's, so the lowering is recorded instead of kept for the rest of the session."""
    from alphalattice.capabilities.domain_contracts import spawn

    lowered: list[str] = []
    monkeypatch.setattr(spawn, "lower_worker_priority", lambda: lowered.append("lowered"))
    return lowered


def _assert_guidance_links_resolve(
    root: Path, names: list[str], *, public_pages: bool = False
) -> None:
    """TE12: parse every shipped Skill/reference/card link in the consumer's layout."""
    parser = MarkdownIt("commonmark").enable("table")
    for name in names:
        source = root / name
        text = source.read_text(encoding="utf-8")
        if source.suffix == ".toml" and source.parent.name == "agents":
            text = tomllib.loads(text)["developer_instructions"]
        if public_pages:
            for imported in re.findall(r"^@([^\s]+)$", text, re.M):
                target = (source.parent / imported).resolve()
                assert target.is_relative_to(root.resolve()), name
                # The person's own layer is imported when present; no release ships it.
                assert target.is_file() or imported.startswith(".alphalattice/user/"), name
        tokens = parser.parse(text)
        while tokens:
            token = tokens.pop()
            tokens.extend(token.children or [])
            attribute = {"link_open": "href", "image": "src"}.get(token.type)
            if attribute is None:
                continue
            href = token.attrGet(attribute)
            assert href is not None, name
            url = urlsplit(href)
            if public_pages and (url.scheme or url.netloc):
                continue  # External destinations are outside this offline file/anchor check.
            assert not (url.scheme or url.netloc or url.query) and (
                public_pages or not url.fragment
            ), f"{name}: {href!r} needs validation beyond the offline local-file audit"
            target = (source.parent / unquote(url.path)).resolve() if url.path else source.resolve()
            assert target.is_relative_to(root.resolve()) and target.is_file(), (
                f"{name}: {href!r} does not resolve to a shipped file: {target}"
            )
            if url.fragment:
                page, repetitions = target.read_text(encoding="utf-8"), {}
                # A name set by hand holds on GitHub and on the site; `{#name}` shows as text there.
                anchors = set(re.findall(r'(?m)^<a id="([\w-]+)"></a>$', page))
                assert not re.search(r"(?m)^#.*\{#", page) or "docs/site/" in target.as_posix()
                headings = parser.parse(page)
                for index, heading in enumerate(headings):
                    if heading.type != "heading_open":
                        continue
                    title = headings[index + 1].content
                    slug = re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")
                    repeated = repetitions.get(slug, 0)
                    anchors.add(f"{slug}-{repeated}" if repeated else slug)
                    repetitions[slug] = repeated + 1
                assert unquote(url.fragment) in anchors, f"{name}: {href!r} has no heading"


@pytest.mark.proves("pipeline.shipped_instruction_links_reach_their_targets")
def test_every_shipped_instruction_link_reaches_its_checkout_target() -> None:
    """Every shipped instruction link reaches its checkout target."""
    from scripts.release.public_manifest import classify

    roots = {"AGENTS.md", "CLAUDE.md", "README.md"}
    scopes = ("docs/public-source/", ".agents/", ".claude/", ".codex/")
    tracked = spawn.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    names = sorted(
        name
        for name in tracked
        if name
        and (name in roots or name.startswith(scopes))
        and not name.endswith(".py")  # a script a page links to is no page
        and classify(name, set(), set(), set())[0] == "PUBLIC"
    )
    assert roots <= set(names)
    assert all(any(name.startswith(scope) for name in names) for scope in scopes)
    _assert_guidance_links_resolve(ROOT, names, public_pages=True)
    config = ROOT / ".codex/config.toml"
    for role in tomllib.loads(config.read_text(encoding="utf-8"))["agents"].values():
        assert (config.parent / role["config_file"]).is_file()


@pytest.mark.parametrize("owner", [evidence_authority_setup, retrieval_pack_setup])
def test_runtime_setup_owners_expose_the_checkout_flags(owner, capsys):
    """requirement: setup is a public src entry as well as a checkout shim."""
    with pytest.raises(SystemExit) as stopped:
        owner.main(["--help"])
    assert stopped.value.code == 0
    assert "usage:" in capsys.readouterr().out


class _Loopback:
    """The loopback ports a Host answers on, and the connections made to them: no socket."""

    def __init__(self) -> None:
        self.live: set[int] = set()
        self.holders: dict[Path, int] = {}  # each data root's lock: the port of its Host
        self.next_port = 41000
        self.foreign: set[int] = set()  # a crashed Host's port another service answers on
        self.closing: set[int] = set()  # a Host that closes each connection after its answer
        self.sent: list[dict[str, object]] = []  # each request body, as it reached a port
        self.retiring: dict[int, Path] = {}
        self.legacy_keys: dict[int, str] = {}
        self.on_retired: dict[int, Callable[[], None]] = {}
        self.stop_answers: dict[int, str] = {}
        self.profiles: dict[int, dict[str, object]] = {}

    def connection(self, host: str, port: int, timeout: float) -> SimpleNamespace:
        ended: list[bool] = []  # this connection, once a closing Host has answered on it

        def connect() -> None:
            if port not in self.live:
                raise ConnectionRefusedError(port)

        def response() -> SimpleNamespace:
            answer = {"cli": "complete", "exit": 0, "stdout": "", "stderr": ""}
            answer = answer if "argv" in self.sent[-1] else {"cli": "local"}  # its handshake
            operation = self.sent[-1].get("operation")
            if operation == "HOST_STOP" and port in self.stop_answers:
                answer = {"status": self.stop_answers[port]}
            if operation == "ACTIVITY_LIST" and port in self.profiles:
                answer = self.profiles[port]
            if operation == "HOST_STOP" and port in self.retiring:
                self.live.remove(port)
                self.retiring[port].unlink()
                if callback := self.on_retired.get(port):
                    callback()
                answer = {"status": "HOST_STOPPING"}
            body = b"<html>another service</html>" if port in self.foreign else json.dumps(answer)
            ended.extend([True] * (port in self.closing))
            return SimpleNamespace(status=200, read=lambda: body)

        def request(_method: str, _path: str, body: bytes, headers: dict[str, str]) -> None:
            if ended:  # as a connection that may not reopen refuses before sending
                raise thin_cli.http.client.NotConnected
            if port in self.legacy_keys:
                assert headers[thin_cli.WORKSPACE_HEADER] == self.legacy_keys[port]
            self.sent.append(json.loads(body))

        return SimpleNamespace(
            connect=connect,
            close=lambda: None,
            port=port,
            request=request,
            getresponse=response,
        )


_TEST_BUILD = ("0.2.9", "blake3:" + "a" * 64)


def _record(
    root: Path,
    workspace: Path,
    port: int,
    *,
    build: tuple[object, object] = _TEST_BUILD,
    legacy: bool = False,
    instance: str = "i" * 16,
) -> Path:
    """Record the current or the release's SHA-256 filename independently from the reader."""
    path = thin_cli.endpoint_path(root, workspace)
    if legacy:
        key = sha256(os.fsencode(os.path.normcase(str(workspace.resolve())))).hexdigest()
        path = path.with_name(key + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "schema_id": "local-research-connection",
                "workspace": str(workspace),
                "workspace_id": workspace.name,
                "url": f"http://127.0.0.1:{port}",
                "instance": instance,
                "token": "t" * 32,
                "build_version": build[0],
                "build_code": build[1],
            }
        ),
        encoding="utf-8",
    )
    return path


def _workspace(path: Path) -> Path:
    path.mkdir(parents=True)
    (path / thin_cli.MANIFEST_NAME).write_text("{}", encoding="utf-8")
    return path.resolve()


RESIDENT = {
    "no-host-running": (1, ["thin:a"]),
    "a-host-running": (0, ["thin:a"]),
    "another-version": (1, ["thin:a"]),
    "0.2.9-sha256-running": (1, ["thin:a"]),
    "0.2.9-sha256-stopped": (1, ["thin:a"]),
    "another-code-build": (1, ["cli:a"]),
    "replacement-during-retirement-thin": (0, ["thin:a"]),
    "replacement-during-retirement-cli": (0, ["cli:a"]),
    "root-lease-race-thin": (1, ["thin:a"]),
    "root-lease-race-cli": (1, ["cli:a"]),
    "retirement-refused-thin": (0, [None]),
    "retirement-deadline-cli": (0, [None]),
    "explicit-stop-handover-listener-closed": (1, ["thin:a"]),
    "explicit-stop-handover-discovery-removed": (1, ["thin:a"]),
    "explicit-stop-handover-lease-released": (1, ["thin:a"]),
    "reuse-detached-launch": (0, ["launch:a"]),
    "reuse-foreground-launch": (0, ["launch:a"]),
    "passive-stop-absent": (0, [None]),
    "passive-discovery": (0, ["discover:a"]),
    "unreadable-build": (1, ["thin:a"]),
    "invalid-setting-predecessor-thin": (0, [None]),
    "invalid-setting-predecessor-cli": (0, [None]),
    "invalid-setting-matching-thin": (0, ["thin:a"]),
    "invalid-setting-matching-cli": (0, ["cli:a"]),
    "two-data-roots": (2, ["thin:a", "thin:b"]),
    "one-data-root-twice": (1, ["thin:a", "thin:a"]),
    "idle-past-its-bound": (1, ["thin:a"]),
    "a-crashed-hosts-record": (1, ["thin:a"]),
    "the-root-serves-another-workspace": (0, [None]),
    "the-root-serves-another-workspace-legacy": (0, [None]),
    "help-starts-nothing": (0, [None]),
    "a-bound-sessions-first-command": (1, ["cli:a"]),
    "an-agent-sessions-first-command": (1, ["thin:a"]),
    "a-bound-command-meets-another-service": (0, [None]),
    "a-bound-command-after-the-host-closed": (0, [None]),
}
"""Each resident-Host case: the Host starts its commands asked for, and the path and workspace
each reached. A Host past its idle bound stays while a Task runs
(test_local_web_service.py:464-471), so it is the running Host's case here."""


def _command(
    argv: list[str], cwd: Path, *, thin: bool = True, hosted: bool = True, entry: bool = False
) -> str | None:
    """The path and workspace a command reached, as the console entry decides: the thin path,
    which starts the Host when none answers, else (a bound session goes there first) the full
    CLI's Host-backed operation, which takes the same start; `--help` starts none. `entry` sends
    it through the console's own entry, which answers from the Host it reached."""
    if entry:
        return None if thin_cli.invoke(argv) is None else "thin:" + cwd.name
    selected = thin_cli.select(argv, cwd) if thin else None
    try:
        serving = None if selected is None else thin_cli._serving(selected)
    except thin_cli.HostStartRefusal:
        return None
    if serving is not None:
        return "thin:" + Path(serving[0]["workspace"]).name
    if not hosted:
        return None
    try:
        return "cli:" + Path(client.attached(cwd).connection.workspace).name
    except client.LocalResearchClientError:  # the full CLI's NO_HOST answer
        return None


def _resident(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    capsys,
    request: pytest.FixtureRequest,
) -> None:
    """A command none answers starts its data root's Host once, through the CLI's own detached
    `serve`, and later commands on that root reach it; each root has its own Host."""
    starts, served = RESIDENT[case]
    loopback, started = _Loopback(), []
    stopping_lease = None
    workspaces = {name: _workspace(tmp_path / name) for name in ("a", "b", "other")}
    roots = {"a": tmp_path / "root-1", "b": tmp_path / "root-2", "other": tmp_path / "root-1"}

    def publish_winner(workspace: Path) -> None:
        loopback.next_port += 1
        root = roots[workspace.name]
        loopback.live.add(loopback.next_port)
        loopback.holders[root] = loopback.next_port
        _record(root, workspace, loopback.next_port, instance="w" * 16)

    def serve_detached(command: list[str], **options: object) -> SimpleNamespace:
        assert command[2:4] == ["alphalattice.control.product_host.composition.entry", "serve"]
        assert command[-2:] == ["--detach", "--no-browser"]
        workspace = Path(command[command.index("--workspace") + 1])
        started.append(workspace.name)
        if case.startswith("root-lease-race-"):
            publish_winner(workspace)
            return SimpleNamespace(returncode=2)
        if (stopping_lease is not None and not stopping_lease.closed) or loopback.holders.get(
            thin_cli.data_root()
        ) in loopback.live:
            return SimpleNamespace(returncode=2)  # the root's lock is held: the launcher refuses
        loopback.next_port += 1
        loopback.live.add(loopback.next_port)
        loopback.holders[thin_cli.data_root()] = loopback.next_port
        _record(thin_cli.data_root(), workspace, loopback.next_port)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(thin_cli.http.client, "HTTPConnection", loopback.connection)
    monkeypatch.setattr(thin_cli.subprocess, "run", serve_detached)
    monkeypatch.setattr(thin_cli, "host_build", lambda: _TEST_BUILD)
    # The patched build is this process's own: a build proof an earlier test's command cached in
    # the process is not read here, and none made under the patch outlives the case.
    for cached in (thin_cli._build, thin_cli._process_stamp):
        cached.cache_clear()
        request.addfinalizer(cached.cache_clear)
    invalid_setting = case.startswith("invalid-setting-")
    if invalid_setting:
        monkeypatch.setenv("ALPHALATTICE_HOST_RESIDENT", "true")
    foreign_builds = {
        "another-version": ("0.2.8", _TEST_BUILD[1]),
        "0.2.9-sha256-running": (None, None),
        "another-code-build": (_TEST_BUILD[0], "blake3:" + "b" * 64),
        "unreadable-build": (_TEST_BUILD[0], {"bad": "identity"}),
        "invalid-setting-predecessor-thin": ("0.2.8", _TEST_BUILD[1]),
        "invalid-setting-predecessor-cli": ("0.2.8", _TEST_BUILD[1]),
    }
    explicit_stop = case.startswith("explicit-stop-handover-")
    occupied_root = case.startswith("the-root-serves-another-workspace")
    if case.startswith("retirement-") or explicit_stop:
        stopping_lease = hold(roots["a"] / "machine" / "host.lock")
        assert stopping_lease is not None
        request.addfinalizer(stopping_lease.close)
        if explicit_stop:
            old = _record(roots["a"], workspaces["a"], 40001)  # listener already closed
            if not case.endswith("-listener-closed"):
                old.unlink()
            if case.endswith("-lease-released"):
                stopping_lease.close()
        else:
            old = _record(roots["a"], workspaces["a"], 40001, build=("0.2.8", _TEST_BUILD[1]))
            loopback.live.add(40001)
            refused = case == "retirement-refused-thin"
            loopback.stop_answers[40001] = "REFUSED" if refused else "HOST_STOPPING"

        def wait_for_stop(check, **_options):
            assert not case.endswith("-lease-released")
            assert not started and not check(1.0)
            if not explicit_stop:
                raise WaitTimeout("simulated stop deadline")
            if case.endswith("-listener-closed"):
                old.unlink()  # the serving session removes discovery before releasing its lease
                assert not check(1.0)
            stopping_lease.close()
            result = check(1.0)
            assert result
            return result

        monkeypatch.setattr(thin_cli, "wait_until", wait_for_stop)
    elif case.startswith("reuse-") or case == "passive-discovery":
        _record(roots["a"], workspaces["a"], 40001)
        loopback.live.add(40001)
        loopback.profiles[40001] = {
            "workspace_id": "a",
            "observer": {
                "host": {"instance": "i" * 16, "pid": 1, "started_at": "2026-12-03T00:00:00+00:00"}
            },
        }
        monkeypatch.setattr(web_launcher, "prepare_native_threads", lambda _workspace: None)
    elif case.startswith("replacement-during-retirement-"):
        record = _record(roots["a"], workspaces["a"], 40001, build=("0.2.8", _TEST_BUILD[1]))
        loopback.live.add(40001)
        loopback.holders[roots["a"]] = 40001
        loopback.retiring[40001] = record
        loopback.on_retired[40001] = lambda: publish_winner(workspaces["a"])
        if case.endswith("-thin"):
            stopping_lease = hold(roots["a"] / "machine" / "host.lock")
            assert stopping_lease is not None
            request.addfinalizer(stopping_lease.close)
            now = [100.0]
            replacement_connections = []
            monkeypatch.setattr(thin_cli, "monotonic", lambda: now[0])

            def near_deadline(check, *, timeout, **_options):
                now[0] += timeout - 0.05
                return check(0.05)

            def connect_replacement(host, port, timeout):
                connection = loopback.connection(host, port, timeout)
                if port == 40001:
                    return connection
                transport = thin_cli._DeadlineSocket(now[0] + timeout)
                request.addfinalizer(transport.close)
                replacement_connections.append(transport)
                connection.sock = transport
                send = connection.request

                def send_on_proven_socket(method, path, body, headers):
                    if "argv" in json.loads(body):
                        now[0] += 0.1  # the command arrives after the handover bound
                    transport._remaining()
                    send(method, path, body, headers)

                connection.request = send_on_proven_socket
                return connection

            monkeypatch.setattr(thin_cli, "wait_until", near_deadline)
            monkeypatch.setattr(thin_cli.http.client, "HTTPConnection", connect_replacement)
    elif case == "a-host-running" or case.startswith("invalid-setting-matching-"):
        _record(roots["a"], workspaces["a"], 40001)
        loopback.live.add(40001)
        loopback.holders[roots["a"]] = 40001
    elif case in foreign_builds:
        legacy = case == "0.2.9-sha256-running"
        record = _record(
            roots["a"], workspaces["a"], 40001, build=foreign_builds[case], legacy=legacy
        )
        loopback.live.add(40001)
        loopback.holders[roots["a"]] = 40001
        loopback.retiring[40001] = record
        if legacy:
            loopback.legacy_keys[40001] = record.stem
    elif case == "0.2.9-sha256-stopped":
        _record(roots["a"], workspaces["a"], 40001, legacy=True)
    elif case == "idle-past-its-bound":
        _record(roots["a"], workspaces["a"], 40001)  # it retired; its port no longer answers
    elif case == "a-crashed-hosts-record":
        _record(roots["a"], workspaces["other"], 40001)  # its lock went with its process
    elif occupied_root:
        from alphalattice.control.product_host.composition.local_web_session import (
            LocalPortfolioWebSession,
        )

        _record(roots["a"], workspaces["a"], 40002)  # stale discovery on the requested workspace
        if case.endswith("-legacy"):
            legacy = _record(
                roots["a"], workspaces["other"], 40001, build=(None, None), legacy=True
            )
            loopback.legacy_keys[40001] = legacy.stem
        else:
            _record(roots["a"], workspaces["other"], 40001)
        stopping_lease = hold(roots["a"] / "machine" / "host.lock")
        assert stopping_lease is not None
        request.addfinalizer(stopping_lease.close)
        loopback.live.add(40001)
        loopback.holders[roots["a"]] = 40001
        monkeypatch.setattr(web_launcher, "prepare_native_threads", lambda _workspace: None)

        def unexpected_launch(*_args, **_kwargs):
            pytest.fail("a launch must leave the authenticated holder alone")

        monkeypatch.setattr(spawn, "detached", unexpected_launch)
        monkeypatch.setattr(LocalPortfolioWebSession, "from_workspace", unexpected_launch)

        def observe_holder_or_expire(check, **_options):
            result = check(1.0)
            if not result:
                raise WaitTimeout("simulated stop deadline")
            return result

        monkeypatch.setattr(thin_cli, "wait_until", observe_holder_or_expire)
    elif case == "a-bound-command-meets-another-service":
        _record(roots["a"], workspaces["other"], 40001)  # its Host crashed; its port was taken
        loopback.live.add(40001)
        loopback.foreign.add(40001)
    elif case == "a-bound-command-after-the-host-closed":
        _record(roots["a"], workspaces["other"], 40001)  # it proves itself, then closes
        loopback.live.add(40001)
        loopback.closing.add(40001)
    names = {
        "two-data-roots": ["a", "b"],
        "one-data-root-twice": ["a", "a"],
    }.get(case, ["a"])
    bound = case in {
        "a-bound-command-meets-another-service",
        "a-bound-command-after-the-host-closed",
    }
    agent = bound or case == "an-agent-sessions-first-command"
    session = {"CLAUDE_CODE_SESSION_ID": "claude-1", "UV_RUN_RECURSION_DEPTH": None}
    session = session if agent else {}
    if agent:  # an installed console on the caller's PATH, as an agent's shell finds it
        console = tmp_path / "bin"
        console.mkdir()
        for launcher in ("alphalattice", "alphalattice.cmd"):
            (console / launcher).write_text("", encoding="utf-8")
            (console / launcher).chmod(0o755)
        monkeypatch.setenv("PATH", str(console) + os.pathsep + os.environ.get("PATH", ""))
        monkeypatch.setattr(tempfile, "tempdir", str(console))
    seen = []
    for name in names:
        with override(Change("data-root", {DATA_ROOT_ENV: str(roots[name]), **session})):
            if case.startswith("reuse-"):

                def unexpected_start(*_args, _name=name, **_kwargs):
                    started.append(_name)
                    raise AssertionError("the matching Host already serves")

                if case == "reuse-detached-launch":
                    monkeypatch.setattr(spawn, "detached", unexpected_start)
                else:
                    from alphalattice.control.product_host.composition.local_web_session import (
                        LocalPortfolioWebSession,
                    )

                    monkeypatch.setattr(
                        LocalPortfolioWebSession, "from_workspace", unexpected_start
                    )
                options = ["--detach"] if case == "reuse-detached-launch" else []
                exit_code = web_launcher.main(["--workspace", str(workspaces[name]), *options])
                answer = json.loads(capsys.readouterr().out)
                assert exit_code == 0, (answer.get("failure_code"), answer.get("cause"))
                assert answer["status"] == "ALREADY_SERVING"
                assert answer["host"]["instance"] == "i" * 16
                # a reuse names no bare address: its fresh-link command, and any offer's launch link
                assert answer["next_commands"][0].endswith("workbench link")
                links = [w.strip('",') for w in json.dumps(answer).split() if "://" in w]
                assert all("/launch?key=" in link for link in links), links
                seen.append("launch:" + Path(answer["workspace"]).name)
                continue
            if case == "passive-stop-absent":
                with pytest.raises(client.LocalResearchClientError, match="service_not_running"):
                    client.LocalResearchClient(workspaces[name])
                seen.append(None)
                continue
            if case == "passive-discovery":
                checked = host_lookup.serving_workspaces(tmp_path)
                assert checked["workspaces"] == [str(workspaces[name])]
                seen.append("discover:" + name)
                continue
            help_only = case == "help-starts-nothing"
            argv = (
                ["--help"] if help_only else ["--workspace", str(workspaces[name]), "study", "list"]
            )
            argv = argv[2:] if bound else argv
            # A simulated console entry owns its build proof for this command only.
            thin_cli._build.cache_clear()
            thin_cli._process_stamp.cache_clear()
            if occupied_root:
                monkeypatch.setattr(sys, "argv", ["alphalattice", *argv])
                launch = ["--workspace", str(workspaces[name]), "--no-browser"]
                for invoke, command in (
                    (entry.main, None),
                    (entry.main, argv),
                    (web_launcher.main, launch),
                    (web_launcher.main, [*launch, "--detach"]),
                ):
                    assert invoke(command) != 0
                    output = capsys.readouterr().out
                    answer = json.loads(output)
                    assert answer["failure_code"] == "data_layer.host_running"
                    assert (
                        answer.get("next_action")
                        == "USE_THE_SERVING_HOST_OR_NAME_A_FRESH_DATA_ROOT"
                    )
                    assert answer["workspace"] == str(workspaces["other"])
                    assert "address" not in answer and "://" not in output
                    assert "t" * 32 not in output
                seen.append(None)
                continue
            if case == "retirement-refused-thin":
                monkeypatch.setattr(sys, "argv", ["alphalattice", *argv])
                assert entry.main() != 0
                answer = json.loads(capsys.readouterr().out)
                assert answer["failure_code"] == "data_layer.host_running"
                assert answer["build_version"] == "0.2.8"
                assert answer["serve_command"].endswith(" serve")
                assert answer["stop_command"].endswith(" host stop")
                assert "0.2.8" in answer["detail"]
                assert "t" * 32 not in json.dumps(answer)
                seen.append(None)
                continue
            if case == "retirement-deadline-cli":
                assert entry.main(argv) != 0
                answer = json.loads(capsys.readouterr().out)
                assert answer["failure_code"] == "local_client.host_handover_pending"
                assert answer["next_action"] == "RETRY_AFTER_THE_HOST_RELEASES_THE_ROOT"
                assert "writer lease" in answer["detail"]
                seen.append(None)
                continue
            if case == "replacement-during-retirement-thin":
                with thin_cli.one_command():
                    try:
                        exit_code = thin_cli.invoke(argv)
                    except thin_cli.DeliveryLost as exc:
                        pytest.fail(f"The verified replacement lost the command: {exc}")
                assert exit_code == 0
                assert len(replacement_connections) == 1  # command used the authenticated socket
                seen.append("thin:" + name)
                continue
            with thin_cli.one_command():  # one console command, as the entry holds it
                seen.append(
                    _command(
                        argv,
                        workspaces[name],
                        thin=case not in {"a-bound-sessions-first-command", "another-code-build"}
                        and not case.endswith("-cli"),
                        hosted=not help_only,
                        entry=agent,
                    )
                )
    assert (len(started), seen) == (starts, served)
    if case.startswith("retirement-"):
        operations = [body for body in loopback.sent if "operation" in body]
        expected = [{"operation": "HOST_STOP"}]
        if case == "retirement-refused-thin":
            expected.append({"operation": thin_cli.CLI_OPERATION})
        assert loopback.live == {40001} and operations == expected
    if explicit_stop or case == "passive-stop-absent":
        assert not loopback.sent
    if occupied_root:
        assert loopback.live == {40001} and {"operation": "HOST_STOP"} not in loopback.sent
    if invalid_setting:
        assert loopback.live == {40001} and {"operation": "HOST_STOP"} not in loopback.sent
    elif case == "replacement-during-retirement-thin":
        assert [body["operation"] for body in loopback.sent] == [
            "HOST_STOP",
            thin_cli.CLI_OPERATION,
            thin_cli.CLI_OPERATION,
        ]
        assert 40001 not in loopback.live
    elif case in foreign_builds or case.startswith("replacement-during-retirement-"):
        assert loopback.sent == [{"operation": "HOST_STOP"}]
        assert 40001 not in loopback.live
    if agent:  # the Host counts the launch it dispatches; the console counts none of its own
        assert not list(console.rglob("*.count"))
    if bound:  # only the handshake, no caller data, on any connection
        assert loopback.sent == [{"operation": thin_cli.CLI_OPERATION}]


AGENT_SESSIONS = {
    "claude-code": {"CLAUDE_CODE_SESSION_ID": "claude-1"},
    "claude-code-under-uv": {"CLAUDE_CODE_SESSION_ID": "claude-1", "UV_RUN_RECURSION_DEPTH": "1"},
    "codex": {"CODEX_THREAD_ID": "codex-1"},
    "both": {"CLAUDE_CODE_SESSION_ID": "claude-1", "CODEX_THREAD_ID": "codex-1"},
    "neither": {},
    "malformed": {"CLAUDE_CODE_SESSION_ID": "not one token"},
}
"""Each case's session variables; both at once, or a value not one token, names no session; under
`uv run`, both sides name the command in uv's tool folder."""


def _agent_session(case: str, request: pytest.FixtureRequest, monkeypatch, tmp_path) -> None:
    """An agent's CLI call, named or left to its binding, takes the thin path to its running Host,
    which counts the launch in the folder the caller's `tempfile` chose (TMPDIR=. here), anchored
    in the caller, and answers as the full CLI does; a call no binding names is the full CLI's.
    A `uv run` call takes the same path, and neither side starts uv to find its command."""
    live, capsys = request.getfixturevalue("live"), request.getfixturevalue("capsys")
    caller, hosts, console = _agent_project(tmp_path), tmp_path / "host-temp", tmp_path / "bin"
    for folder in (hosts, console):
        folder.mkdir()
    for name in ("alphalattice", "alphalattice.cmd"):  # an installed console on the caller's PATH
        (console / name).write_text("", encoding="utf-8")
        (console / name).chmod(0o755)
    monkeypatch.setenv("PATH", str(console) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.delenv("UV_RUN_RECURSION_DEPTH", raising=False)
    uv = tmp_path / "uv-bin"  # a uv that records any start; its tool folder holds the command
    uv.mkdir()
    for name, text in (
        ("uv", f'#!/bin/sh\necho p >>"{uv}/starts"\n'),
        ("uv.cmd", f'@>>"{uv}/starts" echo p\n'),
    ):
        (uv / name).write_text(text, encoding="utf-8")
        (uv / name).chmod(0o755)
    monkeypatch.setenv("PATH", str(uv) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("UV_TOOL_BIN_DIR", os.path.relpath(console, caller))  # uv takes it from cwd
    monkeypatch.chdir(caller)
    monkeypatch.setenv("TMPDIR", ".")
    for _, variable in thin_cli.AGENT_SESSION_VARIABLES:
        monkeypatch.delenv(variable, raising=False)
    for variable, value in AGENT_SESSIONS[case].items():
        monkeypatch.setenv(variable, value)
    chosen = tempfile.gettempdir
    monkeypatch.setattr(tempfile, "tempdir", None)  # the caller's own choice, from its TMPDIR
    monkeypatch.setattr(  # the Host's request thread stands for the Host's own process
        tempfile,
        "gettempdir",
        lambda: str(hosts) if threading.current_thread().name == "local-web-request" else chosen(),
    )
    anchored, temporary = [], cli_invocation.temporary

    def recorded() -> Path:  # the folder the Host counts a forwarded launch in
        folder = temporary()
        if threading.current_thread().name == "local-web-request":
            anchored.append(folder.is_absolute())
        return folder

    monkeypatch.setattr(cli_invocation, "temporary", recorded)

    def answer(printed: str) -> dict[str, object]:
        body = json.loads(printed.strip().splitlines()[-1])
        body.pop("timing")
        return body

    named = {
        "claude-code": "claude-code--claude-1",
        "claude-code-under-uv": "claude-code--claude-1",
        "codex": "codex--codex-1",
    }.get(case)
    launches, workspace = 1, ["--workspace", str(live.workspace)]
    cli.main([*workspace, "task", "list"], serve=lambda _: 99)
    capsys.readouterr()  # a session's first answer alone carries the Workbench step
    lines = [[*workspace, "--view", "full", "task", "list"], ["--view", "full", "task", "list"]]
    if case == "claude-code":  # a bound session's line leaves its workspace to the binding
        assert cli.main([*workspace, "session", "bind"], serve=lambda _: 99) == 0
        launches += 1
        capsys.readouterr()
    elif named is not None:
        lines.pop()
    for argv in lines:
        full_code, full = cli.main(argv, serve=lambda _: 99), answer(capsys.readouterr().out)
        thin_code = thin_cli.invoke(argv)
        if named is None and argv[0] != "--workspace":
            assert thin_code is None  # no session's binding names it: the full CLI answers
            continue
        assert thin_code is not None  # the running Host answered it on the thin path
        launches += 2
        thin = answer(capsys.readouterr().out)
        assert (thin_code, thin.pop("session_launches", None)) == (
            full_code,
            None if full.pop("session_launches", None) is None else launches,
        )
        assert thin == full
    counts = {path.name: path.read_bytes() for path in caller.rglob("*.count")}
    assert list(hosts.iterdir()) == [] and all(anchored) and (named is None or anchored)
    assert counts == ({} if named is None else {f"{named}.count": b"1\n" * launches})
    if case == "claude-code-under-uv":  # the Host names it from the settings and cwd it is sent
        tool = (shutil.which("alphalattice", path=str(console)),)
        assert cli_invocation.command_prefix(tool=True) == tool
        assert cli_invocation.command_prefix() == (str(project_layout.own_launcher()),)
        sent = {key: os.environ[key] for key in thin_cli.CLI_ENVIRONMENT if key in os.environ}
        (own := tmp_path / "host" / "cwd").mkdir(parents=True)
        monkeypatch.chdir(own)  # the Host's own directory, where the relative folder is not
        scope = cli_invocation.CLI_CALL.set(
            cli_invocation.Call(caller, sent, sys.stdout, sys.stderr)
        )
        try:
            assert cli_invocation.command_prefix(tool=True) == tool
        finally:
            cli_invocation.CLI_CALL.reset(scope)
    assert not (uv / "starts").exists()


BUILD_IDENTITY_INPUTS = (
    "wheel-route",
    "wheel-contract",
    "editable-route",
    "editable-declaration",
    "source-declaration",
    "editable-contract",
    "editable-runtime",
    "editable-same-bytes-racy",
    "editable-same-bytes-settled",
    "editable-metadata-restart",
    "editable-changed-bytes-racy",
    "ignored",
)


def _build_identity(changed: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An independent command sees a new build when the running inputs have changed."""
    installed = changed.startswith("wheel-")
    site = tmp_path / "site"
    package = (site if installed else tmp_path / "src") / "alphalattice"
    source = package / "interface/local_application/thin_cli.py"
    source.parent.mkdir(parents=True)
    source.write_text("# same Python source", encoding="utf-8")
    operations = source.with_name("operations.json")
    operations.write_text('{"reads": []}', encoding="utf-8")

    metadata = site / "alphalattice-0.2.12.dist-info"
    metadata.mkdir(parents=True)
    (metadata / "METADATA").write_text("Name: alphalattice\nVersion: 0.2.12\n", encoding="utf-8")
    route = metadata / "entry_points.txt"
    route.write_text("[alphalattice.capabilities]\na = package:First\n", encoding="utf-8")
    project = tmp_path / "pyproject.toml"
    project.write_text(
        '[project]\nversion = "0.2.12"\n'
        '[project.entry-points."alphalattice.capabilities"]\na = "package:First"\n'
        '[tool.setuptools.package-data]\nalphalattice = ["**/*.json"]\n',
        encoding="utf-8",
    )
    runtime = tmp_path / "config/registries/messages.json"
    runtime.parent.mkdir(parents=True)
    runtime.write_text("{}", encoding="utf-8")
    manifest = tmp_path / "config/release/runtime-resources.json"
    manifest.parent.mkdir()
    manifest.write_text(
        json.dumps(
            {
                "files": {"config/registries/messages.json": "catalog"},
                "host_declarations": {},
                "directories": {},
                "development_source_hashes": {},
            }
        ),
        encoding="utf-8",
    )

    def seal_wheel() -> None:
        records = [
            f"{path.relative_to(site).as_posix()},blake3={blake3(path.read_bytes()).hexdigest()},0"
            for path in (source, operations, route)
        ]
        (metadata / "RECORD").write_text("\n".join(records), encoding="utf-8")

    if installed:
        seal_wheel()
    if changed.startswith("source-"):  # a checkout served from its source, nothing installed
        unknown = metadata_module.PackageNotFoundError

        def nothing_installed(name: str) -> metadata_module.Distribution:
            raise unknown(name)

        monkeypatch.setattr(metadata_module, "distribution", nothing_installed)
    monkeypatch.syspath_prepend(str(site))
    monkeypatch.setattr(thin_cli, "__file__", str(source))

    def new_process() -> None:  # a command process: no build read and no stamp accepted yet
        thin_cli._build.cache_clear()
        thin_cli._process_stamp.cache_clear()

    new_process()
    monkeypatch.setattr(thin_cli, "RACY_SECONDS", 0.0)  # the files written above count as settled
    try:
        before = thin_cli.host_build()
        stamp = thin_cli.host_build_stamp()
        assert (stamp is None) is installed  # a wheel's RECORD is read as cheaply as its stamps
        if not installed:  # the next command proves this build by its inputs' stamps, hashing none
            with monkeypatch.context() as unhashed:
                unhashed.setattr(
                    thin_cli.FileDigestTrust, "fresh_digest", lambda *_, **__: pytest.fail("hashed")
                )
                new_process()
                assert thin_cli.matches_host_build(*before, stamp)
        if changed in {
            "editable-same-bytes-racy",
            "editable-same-bytes-settled",
            "editable-metadata-restart",
        }:
            if changed != "editable-metadata-restart":
                operations.write_bytes(operations.read_bytes())
            info = operations.stat()
            os.utime(operations, ns=(info.st_atime_ns, info.st_mtime_ns - 1_000_000_000))
            assert thin_cli._read_stamp() != stamp
            racy = changed == "editable-same-bytes-racy"
            if racy:
                monkeypatch.setattr(thin_cli, "RACY_SECONDS", 3600.0)
            version, code, restarted_stamp = thin_cli._build.__wrapped__()
            assert (version, code) == before
            assert (restarted_stamp is None) is racy
            if changed == "editable-metadata-restart":
                assert thin_cli.matches_host_build(version, code, restarted_stamp)
                record = client.LocalResearchConnection(
                    workspace=str(tmp_path.resolve()),
                    workspace_id="build-identity",
                    url="http://127.0.0.1:40001",
                    instance="0" * 32,
                    token="0" * 32,
                    build_version=version,
                    build_code=code,
                    build_stamp=restarted_stamp,
                )
                monkeypatch.setattr(
                    client.LocalResearchConnection,
                    "read",
                    classmethod(lambda *_, **_options: record),
                )
                assert (
                    client.LocalResearchClient(tmp_path, require_current_build=True).connection
                    == record
                )
                return
            for published in (stamp, None):
                new_process()
                assert thin_cli.matches_host_build(version, code, published)
            return
        if changed == "editable-changed-bytes-racy":
            monkeypatch.setattr(thin_cli, "RACY_SECONDS", 3600.0)
            operations.write_text('{"reads": ["GOAL_LIST"]}', encoding="utf-8")
        elif changed.endswith("-route"):
            route.write_text("[alphalattice.capabilities]\na = package:Second\n", encoding="utf-8")
        elif changed.endswith("-contract"):
            operations.write_text('{"reads": ["GOAL_LIST"]}', encoding="utf-8")
        elif changed in {"editable-declaration", "source-declaration"}:
            project.write_text(project.read_text("utf-8").replace("First", "Second"), "utf-8")
        elif changed == "editable-runtime":
            runtime.write_text('{"entries": {}}', encoding="utf-8")
        else:
            source.with_name("unused.pyc").write_bytes(b"not a build input")
        if installed:
            seal_wheel()
        else:  # a changed input changes the stamps, so the command hashes and sees the new build
            assert (thin_cli._read_stamp() != stamp) is (changed != "ignored")
            # The process that accepted `stamp` keeps that build: a Host restarted on the changed
            # checkout publishes the stamps now on disk, and is another build to this process.
            restarted = thin_cli._build.__wrapped__()
            assert thin_cli.matches_host_build(*restarted) is (changed == "ignored")
        new_process()  # the next process reads its current inputs
        after = thin_cli.host_build()
        assert before[0] == after[0] == "0.2.12"
        assert (before[1] != after[1]) is (changed != "ignored")
        assert thin_cli.matches_host_build(*before, stamp) is (changed == "ignored")
        if not installed:  # trust off is the content-proof path: no stamp is named or taken
            with override(Change("file-trust-off", {"ALPHALATTICE_FILE_TRUST": "0"})):
                new_process()
                current = thin_cli.host_build()
                assert thin_cli.host_build_stamp() is None
                new_process()
                with monkeypatch.context() as hashed:
                    seen: list[Path] = []
                    digest = thin_cli.FileDigestTrust.fresh_digest
                    hashed.setattr(
                        thin_cli.FileDigestTrust,
                        "fresh_digest",
                        lambda path, **kw: seen.append(path) or digest(path, **kw),
                    )
                    assert thin_cli.matches_host_build(*current, thin_cli._read_stamp())
                    assert seen  # the published stamp was not taken: the inputs were hashed
        monkeypatch.setattr(thin_cli, "RACY_SECONDS", 3600.0)  # inputs inside the racy tick
        new_process()
        assert thin_cli.host_build_stamp() is None  # name no stamp: a same-tick rewrite keeps one
    finally:
        new_process()


@pytest.mark.parametrize(
    "case",
    [
        "metadata",
        "version",
        "build-child",
        pytest.param(
            "client-imports",
            marks=pytest.mark.proves(
                "local_application.console_entry_imports_only_the_standard_library"
            ),
        ),
        *(
            pytest.param(
                case, marks=pytest.mark.proves("local_application.one_host_serves_its_data_root")
            )
            for case in RESIDENT
        ),
        *(
            pytest.param(
                f"build-identity:{change}",
                marks=pytest.mark.proves("local_application.one_host_serves_its_data_root"),
            )
            for change in BUILD_IDENTITY_INPUTS
        ),
        *(
            pytest.param(
                f"agent-session:{case}",
                marks=pytest.mark.proves("local_application.agent_calls_count_as_the_full_cli"),
            )
            for case in AGENT_SESSIONS
        ),
        pytest.param(
            "repo-link-first-use",
            marks=pytest.mark.proves(
                "local_application.repo_link_first_use_passes_the_install_smoke"
            ),
        ),
        pytest.param(
            "smoke-diagnostics",
            marks=pytest.mark.proves("local_application.smoke_diagnostics_keep_no_command_output"),
        ),
    ],
    ids=str,
)
def test_the_console_entry_and_runtime_exceptions_are_explicit(
    case, monkeypatch, tmp_path, request, capsys
) -> None:
    """Check installed entries, build settings, Host reuse and the repo-link install smoke."""
    if case in RESIDENT:
        _resident(tmp_path, monkeypatch, case, capsys, request)
        return
    if case.startswith("build-identity:"):
        _build_identity(case.removeprefix("build-identity:"), tmp_path, monkeypatch)
        return
    if case.startswith("agent-session:"):
        _agent_session(case.removeprefix("agent-session:"), request, monkeypatch, tmp_path)
        return
    if case == "version":
        with monkeypatch.context() as patch:
            patch.setattr(
                metadata_module, "distribution", lambda _: SimpleNamespace(version="2.3.4")
            )

            def no_client() -> None:
                pytest.fail("the version command began normal client dispatch")

            patch.setattr(entry, "hand_on_launch", no_client)
            for option in ("--version", "-V"):
                assert entry.main([option]) == 0
                assert capsys.readouterr() == ("alphalattice 2.3.4\n", "")
            patch.setattr(sys, "argv", ["alphalattice", "--version"])
            with pytest.raises(SystemExit) as ended:  # `python -m alphalattice` is the command
                runpy.run_module("alphalattice", run_name="__main__")
            assert (ended.value.code, capsys.readouterr().out) == (0, "alphalattice 2.3.4\n")

            def missing(name: str) -> None:
                raise metadata_module.PackageNotFoundError(name)

            patch.setattr(metadata_module, "distribution", missing)
            assert entry.main(["--version"]) == 1
            out, err = capsys.readouterr()
            assert not out and "installed distribution metadata is unavailable" in err

        output = tmp_path / "answer.json"
        with pytest.raises(SystemExit) as refused:
            entry.main(["--version", "--output", str(output)])
        assert refused.value.code == 1
        assert json.loads(capsys.readouterr().out)["failure_code"] == "local_client.usage_invalid"
        assert not output.exists()

        with pytest.raises(SystemExit) as empty:
            entry.main([])
        assert empty.value.code == 1
        out, err = capsys.readouterr()
        assert "--version or -V" in err
        assert json.loads(out)["failure_code"] == "local_client.usage_invalid"
        return
    if case == "smoke-diagnostics":
        key = "workbench-session-key"
        said = {
            "started": (
                0,
                f"STARTED\nPortfolio Research workspace: http://127.0.0.1:1/#key={key}",
                "",
            ),
            "refused": (2, json.dumps({"failure_code": "local_web.x", "detail": key}), ""),
            "crashed": (1, "", f"Traceback (most recent call last):\nFileNotFoundError: {key}"),
        }
        assert {
            name: wheel_smoke.outcome(subprocess.CompletedProcess([], *answer))
            for name, answer in said.items()
        } == {
            "started": (0, None, None),
            "refused": (2, "local_web.x", None),
            "crashed": (1, None, "FileNotFoundError"),
        }
        return
    if case == "repo-link-first-use":
        folder = tmp_path / "Repo link workspace"
        folder.mkdir()
        wheel_smoke.smoke(
            ["uv", "run", "--project", str(ROOT), "--locked", "alphalattice"],
            cwd=folder,
            launch_workspace=install_smoke.documented_launcher()[0][-3],
        )
        return
    if case == "client-imports":
        probe = """
import json
import sys
before = set(sys.modules)
from alphalattice.control.product_host.composition import entry, mcp_entry

names = {name.split(".", 1)[0] for name in set(sys.modules) - before}
print(json.dumps({
    "third_party": sorted(names - sys.stdlib_module_names - {"__main__", "alphalattice"}),
    "full_cli": "alphalattice.interface.local_application.cli" in sys.modules,
}))
"""
        loaded = spawn.run(
            [sys.executable, "-I", "-B", "-c", probe],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=True,
            timeout=15,
        )
        assert json.loads(loaded.stdout) == {"third_party": [], "full_cli": False}
        return
    if case == "build-child":
        from scripts.release import wheel_build

        calls = []
        monkeypatch.setattr(
            wheel_build.spawn,
            "run",
            lambda *a, **kw: (
                calls.append((a, kw)) or SimpleNamespace(stdout="numpy==2.5.4\nClick==8.5.0\n")
            ),
        )
        retrieval = (ROOT / "config/requirements-retrieval.lock").read_text(encoding="utf-8")
        exported = runtime_requirements().splitlines()
        # the launcher's file carries every retrieval pin; on an overlap the runtime lock's wins
        assert exported[:2] == ["numpy==2.5.4", "Click==8.5.0"]
        assert exported[2:] == [
            line for line in retrieval.splitlines() if line.split("==")[0] not in {"numpy", "click"}
        ]
        assert calls[0][0][0][:2] == ["uv", "export"]
        assert calls[0][1]["check"] and calls[0][1]["text"]
        return
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["tool"]["uv"]["package"] is True
    assert project["project"]["scripts"] == {
        "alphalattice": "alphalattice.control.product_host.composition.entry:main",
        "alphalattice-mcp": "alphalattice.control.product_host.composition.mcp_entry:main",
    }
    assert project["build-system"] == {
        "requires": ["setuptools==84.2.1", "psutil==7.2.2", "blake3==1.0.12"],
        "build-backend": "setuptools.build_meta",
    }
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert set(manifest["checkout_only"]) == CHECKOUT_ONLY
    assert set(manifest["development_source_hashes"]) == SOURCE_HASHES
    assert all(manifest["checkout_only"].values())
    assert all(manifest["development_source_hashes"].values())
    named = {
        name
        for path in (ROOT / "src").rglob("*.py")
        for name in re.findall(r'runtime_json\(\s*"([^"]+)"', path.read_text(encoding="utf-8"))
    }
    assert {name for name in named if not name.startswith("src/")} <= set(resource_files())


def test_both_guides_start_with_the_editable_leg_and_name_the_installed_leg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Control: Launch guides retain usable editable and installed command forms."""
    forward = (ROOT / "docs/agents/run-a-strategy-forward.md").read_text(encoding="utf-8")
    assert "Once a project's `FIRST_USE` Goal is complete" in " ".join(forward.split())
    owner = ".agents/skills/alphalattice-research/references/operating.md"
    skill = (ROOT / owner).parents[1] / "SKILL.md"
    assert " operating," in skill.read_text(encoding="utf-8")
    study = (ROOT / "docs/agents/run-a-study.md").read_text(encoding="utf-8")
    for row in project_layout.runtime_json(
        "src/alphalattice/foundation/resources/script-libraries.json"
    ).values():
        assert f"`{row['module']}`" in study and row["use"] in study
    guide = (ROOT / owner).read_text(encoding="utf-8")
    assert guide.index("uv sync --locked") < guide.index("wheel")
    assert "function alphalattice" not in guide
    assert all(line in guide for line in native_bridge.TOOL_INSTALL)  # a first use offers it
    # The guides install a wheel built from this tree or a 3.14 release, named by placeholder;
    # the Host fills its own installed version in at run time.
    assert all(line.format(version="<version>") in guide for line in native_bridge.WHEEL_INSTALL)
    copy = ROOT / ".claude/skills/alphalattice-research/references/operating.md"
    text = copy.read_text(encoding="utf-8")
    assert text.count("alphalattice-<version>-py3-none-any.whl") == 2
    # Every install text naming this version's wheel installs it on the Python series it declares.
    project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
    released = f"alphalattice-{project['version']}-py3-none-any.whl"
    series = re.match(r">=(\d+\.\d+),", project["requires-python"])
    assert series is not None
    python = re.compile(r"--python (\S+)")
    for name in (
        owner,
        ".claude/skills/alphalattice-research/references/operating.md",
        "README.md",
        "README.zh-CN.md",
        "scripts/release/launchers.md",
    ):
        lines = (ROOT / name).read_text(encoding="utf-8").splitlines()
        named = [python.findall(line) for line in lines if released in line]
        assert all(found == [series.group(1)] for found in named if found), name
    # Codex starts project servers once, at session start, with the person's token. A local
    # release folder's declaration names its wheel and runtime files by file URI, each by sha256.

    wheel, folder = tmp_path / "dist" / released, tmp_path / "release folder"
    wheel.parent.mkdir()
    dist_info = f"alphalattice-{project['version']}.dist-info"
    with zipfile.ZipFile(wheel, "w") as package:
        metadata = (
            f"Metadata-Version: 2.4\nName: alphalattice\nVersion: {project['version']}\n"
            f"Requires-Python: >={series.group(1)},<4\n"
        )
        package.writestr(f"{dist_info}/METADATA", metadata)
        package.writestr(
            f"{dist_info}/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
        )
        for name in install_smoke.SIDECARS:
            package.writestr(install_smoke.RUNTIME + name, name)
    install_smoke.release_assets(folder, wheel)
    pinned = tomllib.loads((folder / ".codex/config.toml").read_text(encoding="utf-8"))
    server = pinned["mcp_servers"]["alphalattice"]
    files = [folder / released, *(folder / f"alphalattice-{n}" for n in install_smoke.SIDECARS)]
    prefix = [*install_smoke.BOOT_LAUNCH, "--python", series.group(1), "python", "-I", "-c"]
    launch, boot_at = server["args"], len(prefix)
    assert server["command"] == "uv" and launch[:boot_at] == prefix
    assert {"--no-project", "--no-config", "--isolated", "--managed-python"} <= set(prefix)
    assert launch[boot_at + 1 :: 2] == [file.as_uri() for file in files]
    assert server["startup_timeout_sec"] >= 300
    # Codex builds its first tool list after one second unless told to wait for the server, and
    # waits no longer than this for one that never starts, whose session then answers without it.
    assert pinned["mcp_optional_startup_grace_ms"] == CODEX_START_WAIT_MS
    assert server["startup_timeout_sec"] * 1000 > CODEX_START_WAIT_MS
    hashes = [hashlib.sha256(file.read_bytes()).hexdigest() for file in files]
    assert launch[boot_at + 2 :: 2] == hashes
    # The boot runs no uv or interpreter of the folder: a planted uv.exe and .venv stay idle,
    # and the trusted uv starts windowless from the verified private copies, on PyPI alone.
    (folder / "uv.exe").write_bytes(b"planted")
    (folder / ".venv/Scripts").mkdir(parents=True)
    trusted, launched = tmp_path / "tools" / "uv.exe", []
    monkeypatch.chdir(folder)
    monkeypatch.setenv("UV_DEFAULT_INDEX", "https://mirror.invalid/simple")
    monkeypatch.setenv("UV_INDEX", "https://other.invalid/simple")

    def popen(command: list[str], **options: object) -> SimpleNamespace:
        pipes = {name: io.BytesIO() for name in ("stdin", "stdout", "stderr")}
        if command[-1]:  # the server's start: the look at uv's cache and the install run no code
            folder_read = Path(str(options["cwd"]))
            launched.append((command, folder_read, sorted(p.name for p in folder_read.iterdir())))
            environment = options["env"]
            assert isinstance(environment, dict)
            launched.append((options["creationflags"], options["stdin"], options["stdout"]))
            launched.append(sorted(key for key in environment if key.startswith("UV_INDEX")))
            launched.append(environment.get("UV_DEFAULT_INDEX"))
        return SimpleNamespace(wait=lambda seconds: 0, **pipes)

    given = ast.literal_eval(launch[boot_at].rsplit("\nmain", 1)[1])
    (tmp_path / "private").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "private"))
    monkeypatch.setattr(signal, "signal", lambda *_: None)
    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setattr(release_boot, "with_this_process", lambda child: None)
    # The start's end leaves the process: here it only waits for the start's work.
    monkeypatch.setattr(release_boot.Start, "end", lambda _, worker: worker and worker.join())

    def boot(uv: Path) -> str:
        monkeypatch.setenv("UV", str(uv))
        monkeypatch.setattr(sys, "argv", ["-c", *launch[boot_at + 1 :]])
        monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO()))
        try:
            release_boot.main(*given)
        except SystemExit as ended:
            return str(ended.code)
        return capsys.readouterr().err

    assert boot(folder / "uv.exe").startswith("release_boot.untrusted_tool")
    assert not launched
    assert boot(trusted) == ""
    (command, cwd, held), streams, indexes, default = launched
    assert command[:3] == [str(trusted), "tool", "run"] and "--no-config" in command
    assert command[command.index("--from") + 1] == f"./{released}"
    assert command[command.index("--default-index") + 1] == "https://pypi.org/simple"
    assert (indexes, default) == ([], None)  # no inherited index reaches uv
    assert cwd != folder.resolve() and held == sorted(file.name for file in files)
    windowless = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    assert streams == (windowless, subprocess.PIPE, subprocess.PIPE)
    for changed in (files[0], files[1]):  # the wheel, then a runtime file
        original = changed.read_bytes()
        changed.write_bytes(b"changed")
        assert boot(trusted).startswith(f"release_boot.hash_mismatch: {changed.as_uri()}")
        changed.write_bytes(original)
    files[1].unlink()
    assert boot(trusted).startswith(f"release_boot.download_failed: {files[1].as_uri()}")
    # The locked install asks nothing and stays online unless the person asks otherwise.
    copy = ".claude/skills/alphalattice-research/references/operating.md"
    for name in (owner, copy):
        words = " ".join((ROOT / name).read_text(encoding="utf-8").split())
        assert "under the first use's delegation" in words and "not an offline install" in words
    pages = [ROOT / "docs/agents" / f"{name}.md" for name in ("on-codex", "open-the-workspace")]
    words = " ".join(" ".join(page.read_text(encoding="utf-8") for page in pages).split())
    assert all(fact in words for fact in ("`--offline` only if", "first reply", "session start"))
    # A session without the server gives the person the cause and the whole remedy in one line,
    # the same each time, and the rule to look for tools once covers only a tool already found.
    remedy = "open a new session in this folder and send the request"
    retry = (remedy, "plugin", "trust", "check the network")
    refusal = catalog_words()["host.start.codex_mcp"]
    owners = (words, " ".join(guide.split()), refusal["en"])
    assert all(fact in owner for fact in retry for owner in owners)
    assert all(fact in refusal["zh-CN"] for fact in ("新开一个会话", "插件", "信任", "检查网络"))
    assert "Do not rediscover" in words and "once `serve_workspace` is listed" in guide
    assert "absolute prefix" in guide and "no shell update" in guide
    assert all(value in guide for value in ("uv tool dir", "fresh shell", "continue_here"))
    assert "Activate.ps1" not in guide and "$ws" not in guide
    assert "uv run alphalattice" in guide and "python scripts/run_alphalattice.py" in guide
    assert "editable" in guide and "no checkout" in guide


@pytest.mark.parametrize(
    "missing",
    [
        pytest.param(None, id="complete"),
        pytest.param(".codex/agents", id="missing-declared-directory"),
        pytest.param(
            "src/alphalattice/interface/local_application/assets/workbench.html",
            id="missing-workbench-output",
        ),
    ],
)
# Both lock exports inherit the Python selection from the test's child environment.
@override(Change("wheel-test-python", {"UV_PYTHON": sys.executable}))
def test_a_built_wheel_holds_the_exact_runtime_content_set(
    tmp_path: Path, missing: str | None
) -> None:
    """requirement: actual wheel entries and bytes hold every declared runtime resource."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    patterns = project["tool"]["setuptools"]["package-data"]["alphalattice"]
    package = ROOT / "src/alphalattice"
    wheel_value = os.environ.get("ALPHALATTICE_TEST_WHEEL")
    if wheel_value and missing is None:
        wheel = Path(wheel_value)
    else:
        source = tmp_path / "source"
        tracked = spawn.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
        names = (
            set(filter(None, tracked))
            | {path.relative_to(ROOT).as_posix() for path in package.rglob("*.py")}
            | {
                path.relative_to(ROOT).as_posix()
                for pattern in patterns
                for path in package.glob(pattern)
                if path.is_file()
            }
        )
        for name in sorted(names):
            if missing is not None and (name == missing or name.startswith(missing + "/")):
                continue
            target = source / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, target)
        stale = source / "build/lib/alphalattice/retired_v429_module.py"
        stale.parent.mkdir(parents=True, exist_ok=True)
        stale.write_text("raise RuntimeError('retired staging file')\n", encoding="utf-8")
        built = spawn.run(
            [
                "uv",
                "build",
                "--wheel",
                "--offline",
                "--python",
                sys.executable,
                "--out-dir",
                str(tmp_path),
            ],
            cwd=source,
            env=os.environ | {"UV_PYTHON": sys.executable},
            capture_output=True,
        )
        if missing is None:
            assert built.returncode == 0, built.stderr.decode("utf-8", errors="replace")
        if missing is not None:
            assert built.returncode != 0
            if missing.endswith("workbench.html"):
                assert b"install_smoke.assets_stale" in built.stderr, built.stderr.decode("utf-8")
                assert b"workbench.html" in built.stderr
                assert b"scripts/build_local_web_ui.py --product" in built.stderr
            else:
                assert f"wheel.runtime_resource_missing:{missing}".encode() in built.stderr
            assert not list(tmp_path.glob("*.whl"))
            return
        wheel = next(tmp_path.glob("*.whl"))
    expected = {path.relative_to(ROOT / "src").as_posix() for path in package.rglob("*.py")}
    expected.update(
        path.relative_to(ROOT / "src").as_posix()
        for pattern in patterns
        for path in package.glob(pattern)
        if path.is_file()
    )
    inputs = resource_files()
    assert "config/registries/messages.json" in inputs
    expected.update("alphalattice/_runtime/" + name for name in inputs)
    from alphalattice.capabilities.domain_contracts.runtime_resources import AGENT_APP_FILES

    expected.add("alphalattice/_runtime/" + AGENT_APP_FILES)
    expected.add("alphalattice/_runtime/config/release/source-hashes.json")
    expected.add("alphalattice/_runtime/config/release/runtime-requirements.txt")
    expected.add("alphalattice/_runtime/config/release/runtime-overrides.txt")
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        assert not any("/recorded_demo_v1/" in name for name in names)
        assert {name for name in names if ".dist-info/" not in name} == expected
        metadata_path = next(name for name in names if name.endswith(".dist-info/METADATA"))
        metadata = BytesParser(policy=default).parsebytes(archive.read(metadata_path))
        assert metadata["Description-Content-Type"] == "text/markdown"
        links = _DescriptionLinks(metadata.get_payload(decode=True).decode("utf-8")).links
        source_links = _DescriptionLinks((ROOT / "README.md").read_text("utf-8")).links
        ref = f"v{metadata['Version']}" if wheel_value else "main"
        repository = f"https://github.com/xinglin-li/alphalattice/blob/{ref}/"
        images = f"https://raw.githubusercontent.com/xinglin-li/alphalattice/{ref}/"
        expected_links = []
        for attribute, target in source_links:
            if not urlsplit(target).scheme and not urlsplit(target).netloc:
                base = repository if attribute == "href" else images
                target = urljoin(base, "README.md" + target if target.startswith("#") else target)
            expected_links.append((attribute, target))
        assert links == expected_links
        assert any(src.startswith(images + "docs/assets/readme/") for _, src in links)
        assert set(metadata.get_all("Project-URL")) == {
            "Homepage, https://alphalattice.dev/",
            "Source, https://github.com/xinglin-li/alphalattice",
            "Release notes, https://github.com/xinglin-li/alphalattice/blob/main/docs/public-source/release-notes.md",
            "Issues, https://github.com/xinglin-li/alphalattice/issues",
        }
        assert metadata["License-Expression"] == "Apache-2.0"
        assert {
            "Development Status :: 4 - Beta",
            "Operating System :: Microsoft :: Windows",
            "Topic :: Office/Business :: Financial :: Investment",
            "Topic :: Scientific/Engineering",
        } <= set(metadata.get_all("Classifier"))
        assert "quantitative research" in metadata["Keywords"]
        entry = next(name for name in names if name.endswith(".dist-info/entry_points.txt"))
        entry_points = ConfigParser(interpolation=None)
        entry_points.optionxform = str
        entry_points.read_string(archive.read(entry).decode())
        declared = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
        assert {group: dict(entry_points[group]) for group in entry_points.sections()} == {
            "console_scripts": declared["scripts"],
            **declared["entry-points"],
        }
        for name in inputs:
            assert archive.read("alphalattice/_runtime/" + name) == (ROOT / name).read_bytes()
        hashes = json.loads(archive.read("alphalattice/_runtime/config/release/source-hashes.json"))
        assert hashes == {
            name: "blake3:" + blake3((ROOT / name).read_bytes()).hexdigest()
            for name in SOURCE_HASHES
        }
        requirements = archive.read("alphalattice/_runtime/config/release/runtime-requirements.txt")
        assert requirements.decode() == runtime_requirements()
        overrides = archive.read("alphalattice/_runtime/config/release/runtime-overrides.txt")
        assert overrides.decode().splitlines() == project["tool"]["uv"]["override-dependencies"]
        assert "-e ." not in requirements.decode()
        assert not any(
            name.startswith(("scripts/", "tests/", "devtools/", "workspaces/")) for name in names
        )
        for name in ("workbench.html", "workbench-manifest.json"):
            assert f"alphalattice/interface/local_application/assets/{name}" in names


def test_resource_names_and_printed_commands_survive_the_installed_layout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Control: Installed layouts retain canonical resources and usable printed commands."""
    installed = tmp_path / "site-packages/alphalattice/_runtime"
    source = installed.parent / "capabilities/domain_contracts/source_identity.py"
    assert project_layout.source_root(installed) == tmp_path / "site-packages"
    assert (
        project_layout.resource_path(
            installed, "src/alphalattice/capabilities/domain_contracts/source_identity.py"
        )
        == source
    )
    assert (
        project_layout.tracked_path(installed, source)
        == "src/alphalattice/capabilities/domain_contracts/source_identity.py"
    )
    assert project_layout.tracked_path(installed, installed / "uv.lock") == "uv.lock"
    for name in ("", "../outside", str(tmp_path.resolve())):
        with pytest.raises(ValueError, match="resource_path_invalid"):
            project_layout.resource_path(installed, name)
    for name in resource_files():
        if name.startswith("config/registries/"):
            destination = installed / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes((ROOT / name).read_bytes())
    monkeypatch.setattr(project_layout, "resolve_playpen_root", lambda _: installed)
    command = ("alphalattice",)
    assert project_layout.command_prefix() == command
    assert cli_contract.entry(tmp_path) == (*command, "--workspace", str(tmp_path.resolve()))
    from alphalattice.interface.local_application import client

    answer = client._write_bundle(
        tmp_path / "bundle",
        {"files": [{"name": "answer.json", "text": "{}"}]},
        prefix=cli_contract.entry(tmp_path),
    )
    assert answer["submit_arguments"][:2] == ["--workspace", str(tmp_path.resolve())]
    assert answer["submit_command"].lstrip("& ").startswith("alphalattice")


def _check_installed_roles_follow_the_profile(tmp_path, monkeypatch):
    """Discover roles from the project declaration at the profile's own path."""
    from alphalattice.interface.local_application import native_setup, native_usage

    codex = native_setup.native_profile("codex").model_copy(
        update={"configuration": "native/declaration.toml"}
    )
    claude = native_setup.claude_profile()
    project, resources = tmp_path / "project", tmp_path / "installed"
    for directory, name in (
        (project, "alphalattice_project"),
        (resources, "alphalattice_resource"),
    ):
        declaration = directory / codex.configuration
        declaration.parent.mkdir(parents=True)
        declaration.write_text(f'[agents.{name}]\nmodel = "fixture"\n', encoding="utf-8")
    lookups = []

    def read(host):
        lookups.append(host)
        return {"codex": codex, "claude-code": claude}[host]

    monkeypatch.setattr(native_setup, "ROOT", project)
    monkeypatch.setattr(native_setup, "RESOURCE_ROOT", resources)
    monkeypatch.setattr(native_setup, "INSTALLED", True)
    with native_usage.native_host_scope(read):
        assert native_setup._roles() == ["alphalattice_project"]
    assert lookups == ["codex"]


@pytest.mark.parametrize("host", ["codex", "claude-code"])
@pytest.mark.parametrize("off_path", [False, True, "source"])
def test_installed_configure_copies_guidance_unchanged_and_refuses_an_overwrite(
    host: str,
    off_path: bool | str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Configured cards resolve off-PATH tools and preserve other guidance and personal edits."""
    if off_path:
        uv = shutil.which("uv")
        assert uv
        bare, binary = tmp_path / "uv-only", tmp_path / "tool bin 雪"
        bare.mkdir()
        binary.mkdir()
        shutil.copy2(uv, bare / Path(uv).name)
        path = binary / ("alphalattice.exe" if os.name == "nt" else "alphalattice")
        path.write_bytes(b"")
        path.chmod(0o755)
        monkeypatch.setenv("PATH", str(bare))
        monkeypatch.setenv("UV_TOOL_BIN_DIR", str(binary))
        launcher = shutil.which("alphalattice", path=str(binary))
        assert launcher
        assert shutil.which("alphalattice") is None and project_layout.tool_command() == (launcher,)

    catalog = "src/alphalattice/foundation/resources/script-libraries.json"
    project_catalog = ".agents/script-libraries.json"

    def unchanged(name):
        shown, original = (project / name).read_bytes(), (ROOT / name).read_bytes()
        role = host == "claude-code" and name.startswith(".claude/agents/")
        if (not off_path and not role) or Path(name).suffix not in {".md", ".toml"}:
            assert shown == original
            return
        shown, original = shown.decode(), original.decode()
        ordinary_launcher = launcher if off_path else "alphalattice"
        prefixes = (
            "& '" + ordinary_launcher.replace("'", "''") + "'",
            shlex.quote(Path(ordinary_launcher).as_posix()),
        )
        if off_path and os.name == "nt":  # one line for every shell, the drive's letter unquoted
            place = Path(launcher).as_posix()
            prefixes = (f'{place[0]}"{place[1:]}"',) * 2
        shared = name == "AGENTS.md" or name.startswith(".agents/")
        if shared and re.search(r"(?:`|Bash\(|\n)alphalattice ", original):
            assert any(prefix in shown for prefix in prefixes)
            words = project_layout.runtime_json("config/registries/messages.json")["entries"][
                "setup.tool.prefixes"
            ]["words"]["en"].format(powershell=prefixes[0], posix=prefixes[1])
            block = (
                f"<!-- alphalattice-command-prefix -->\n{words}\n"
                "<!-- /alphalattice-command-prefix -->\n\n"
            )
            assert shown.count(block) == 1
            shown = shown.replace(block, "", 1)

        def restore(text):
            if name.startswith(".claude/agents/"):
                before = re.search(r"(?m)^tools: [^\n]+", original)
                after = re.search(r"(?m)^tools: [^\n]+", text)
                assert (before is None) == (after is None)
                if before is not None and after is not None:
                    scoped = {"bundle submit", "committee submit", "committee wait"}
                    bundle = request_offers.bundle_command(project_layout.bundle_tool_command())

                    def installed_rule(match):
                        prefix = bundle if match[1] in scoped else prefixes[1]
                        return f"Bash({prefix} {match[1]}:*)"

                    expected = re.sub(
                        r"Bash\(alphalattice ([^)]*):\*\)",
                        installed_rule,
                        yaml.safe_load(before[0])["tools"],
                    )
                    assert yaml.safe_load(after[0]) == {"tools": expected}
                    text = text[: after.start()] + before[0] + text[after.end() :]
            for prefix in prefixes:
                text = text.replace(prefix, "alphalattice")
            return text

        if name.endswith(".toml"):
            data = tomllib.loads(shown)
            shown = data["developer_instructions"]
            data["developer_instructions"] = restore(shown)
            assert data == tomllib.loads(original)
        else:
            assert restore(shown) == original
        # The tools equality above already checks commands pinned to the bundle launcher.
        prose = original.split("\n---\n", 1)[1] if role else original
        if off_path and not shared and re.search(r"(?:`|Bash\(|\n)alphalattice ", prose):
            assert any(prefix in shown for prefix in prefixes)

    resources = list(resource_files())
    if off_path == "source":
        resources.append(".venv/" + ("Scripts/python.exe" if os.name == "nt" else "bin/python"))
    guidance = [
        name
        for name in resources
        if name.endswith((".md", ".toml")) and ("skills" in Path(name).parts or "/agents/" in name)
    ]
    _assert_guidance_links_resolve(ROOT, guidance)
    installed = (
        tmp_path / "checkout"
        if off_path == "source"
        else tmp_path / "site-packages/alphalattice/_runtime"
    )
    for name in resources:
        destination = installed / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        source = Path(sys.executable) if name.startswith(".venv/") else ROOT / name
        destination.write_bytes(source.read_bytes())
    for name in (
        catalog,
        "src/alphalattice/interface/local_application/operations.json",
        "src/alphalattice/interface/local_application/requests.json",
    ):
        destination = runtime_resources.resource_path(installed, name)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, destination)
    project = installed if off_path == "source" else tmp_path / "agent-project"
    if host == "codex" and off_path is False:
        existing = project / ".codex/config.toml"
        existing.parent.mkdir(parents=True)
        existing.write_bytes(b'[mcp_servers.other]\ncommand = "other-mcp"\n')
    monkeypatch.setattr(native_setup, "INSTALLED", off_path != "source")
    monkeypatch.setattr(native_setup, "RESOURCE_ROOT", installed)
    monkeypatch.setattr(native_setup, "ROOT", project)
    monkeypatch.setattr(native_setup.sys, "argv", ["native", "configure", "--host", host])
    exit_code = native_setup.main()
    configured = capsys.readouterr().out
    assert exit_code == 0, configured
    assert json.loads(configured)["status"] == "LOCAL_DECLARATIONS_VALIDATED"
    unchanged("AGENTS.md")
    if off_path != "source":
        assert (project / project_catalog).read_bytes() == (ROOT / catalog).read_bytes()
    host_directory = ".codex/" if host == "codex" else ".claude/"
    directories = [
        name
        for name in json.loads(MANIFEST.read_text(encoding="utf-8"))["directories"]
        if name.startswith((".agents/", host_directory))
    ]
    copied_resources = [
        name
        for name in resources
        if any(name.startswith(directory + "/") for directory in directories)
    ]
    for name in copied_resources:
        unchanged(name)
    if off_path:
        from scripts import materialize_claude_host as cards

        assert "`alphalattice workspace show`" in cards.command_block("alphalattice_risk")
    configured_guidance = [name for name in guidance if name in copied_resources]
    shipped = shipped_digests()  # as a version of a project's prompts is told from the person's
    for name in configured_guidance:
        version = {"path": name, "blake3": digest((project / name).read_bytes())}
        assert whose([version], shipped) == "ours", name
    _assert_guidance_links_resolve(project, configured_guidance)
    _assert_guidance_links_resolve(project, ["AGENTS.md"], public_pages=True)
    if host == "codex":
        config = tomllib.loads((project / ".codex/config.toml").read_text(encoding="utf-8"))
        hooks = config.get("hooks", {})
        assert config["mcp_servers"]["alphalattice"]["tool_timeout_sec"] == 540
        assert config["mcp_optional_startup_grace_ms"] == CODEX_START_WAIT_MS
        if off_path is False:
            assert config["mcp_servers"]["other"] == {"command": "other-mcp"}
    else:
        assert (project / "CLAUDE.md").read_bytes() == (ROOT / "CLAUDE.md").read_bytes()
        hooks = json.loads((project / ".claude/settings.json").read_text(encoding="utf-8")).get(
            "hooks", {}
        )
    assert not hooks
    assert native_setup.session_project(project, host) == project
    marker = project / host_directory / native_setup.PROJECT_DECLARATION_NAME
    assert json.loads(marker.read_bytes()) == {
        "schema": native_setup.PROJECT_DECLARATION_SCHEMA,
        "host": host,
    }
    native_setup.sys.argv[-1] = "claude-code" if host == "codex" else "codex"
    assert native_setup.main() == 0
    capsys.readouterr()
    declaration = project / (".codex/config.toml" if host == "codex" else ".claude/settings.json")
    if host == "codex" and off_path is False:  # a wait the person set stands
        ours = declaration.read_bytes()
        theirs = ours.replace(b"grace_ms = %d" % CODEX_START_WAIT_MS, b"grace_ms = 5000")
        declaration.write_bytes(theirs)
    native_setup.sys.argv[-1] = host
    assert native_setup.main() == 0
    capsys.readouterr()
    if host == "codex" and off_path is False:
        assert ours != theirs == declaration.read_bytes()
    foreign = {"matcher": "Explore", "hooks": [{"type": "command", "command": "foreign-hook"}]}
    if host == "claude-code":
        declaration.write_text(
            json.dumps({"permissions": {"allow": ["Read"]}, "hooks": {"SubagentStart": [foreign]}}),
            encoding="utf-8",
        )
    else:
        with declaration.open("a", encoding="utf-8") as stream:
            stream.write(
                '\n[[hooks.SubagentStart]]\nmatcher = "Explore"\n'
                '[[hooks.SubagentStart.hooks]]\ntype = "command"\ncommand = "foreign-hook"\n'
            )
    foreign_bytes = declaration.read_bytes()
    assert native_setup.main() == 0
    assert json.loads(capsys.readouterr().out)["retired_hook_groups_removed"] == 0
    assert declaration.read_bytes() == foreign_bytes
    if host == "codex" and off_path is False:
        with monkeypatch.context() as installed_paths:
            _check_installed_roles_follow_the_profile(tmp_path / "role-path", installed_paths)
        supplied = (
            b'[mcp_servers.alphalattice]\ncommand = "alphalattice-mcp"\n'
            b'args = ["--workspace", "other-workspace"]\n',
            b'mcp_servers = {other = {command = "other-mcp"}}\n',
        )
        for existing in supplied:
            declaration.write_bytes(existing)
            assert native_setup.main() == 0, capsys.readouterr().out
            capsys.readouterr()
            configured = declaration.read_bytes()
            # The wait holds a turn for every server, so it comes only with ours, above the tables.
            ours = b"[mcp_servers.alphalattice]" in existing
            wait = b"mcp_optional_startup_grace_ms = %d\n" % CODEX_START_WAIT_MS if ours else b""
            assert configured.startswith(wait + existing)
            assert (
                tomllib.loads(configured.decode())["mcp_servers"]
                == tomllib.loads(existing.decode())["mcp_servers"]
            )
        table = b"[agents.alphalattice_factor]\n"
        assert table in foreign_bytes
        conflict = foreign_bytes.replace(table, table + b'custom_setting = "kept"\n', 1)
        declaration.write_bytes(conflict)
        assert native_setup.main() == 0
        profile = json.loads(capsys.readouterr().out)
        assert profile["status"] == "LOCAL_DECLARATIONS_DIFFER"
        changed = {"file": ".codex/config.toml", "entry": "agents.alphalattice_factor"}
        assert profile["kept"] == [changed]
        assert changed["entry"] in profile["detail"]
        assert declaration.read_bytes() == conflict
        declaration.write_bytes(foreign_bytes)
    if host == "claude-code" and off_path is True:
        roles = project / ".claude" / "agents"
        analyst, cro = [roles / f"alphalattice_{name}.md" for name in ("evidence_analyst", "cro")]
        before = {path: path.read_bytes() for path in (analyst, cro)}
        with monkeypatch.context() as ephemeral:
            launch = (launcher,)  # a bundle's rule by the tool's place, as an earlier setup's
            ephemeral.setattr(project_layout, "own_launch", lambda: launch)
            host_profile = native_setup.native_profile(host)
            ordinary = native_setup._installed_command_renderer((launcher,), host_profile)
            originals = {role.relative_to(project).as_posix(): role for role in (analyst, cro)}
            versions = native_setup._project_role_tools(
                (launcher,),
                (launch,),
                {name: ordinary((installed / name).read_bytes(), name) for name in originals},
                host_profile.markdown_setup,
            )
            previous = {}
            for role in (analyst, cro):
                relative = role.relative_to(project).as_posix()
                legacy = versions[launch][relative]
                assert legacy != before[role] and launcher.replace("\\", "/")[3:].encode() in legacy
                previous[role] = legacy
                role.write_bytes(legacy)
            edited = previous[cro] + b"\nCustom role instructions.\n"
            cro.write_bytes(edited)
            assert native_setup.main() == 0
            changed = cro.relative_to(project).as_posix()
            beside = f"{native_setup.SHIPPED_FOLDER}/{changed}"
            assert json.loads(capsys.readouterr().out)["kept"] == [{"file": changed, "new": beside}]
            assert analyst.read_bytes() == before[analyst]
            assert cro.read_bytes() == edited
            assert (project / beside).read_bytes() == before[cro]
            cro.write_bytes(previous[cro])
            status = native_setup.main()
            configured = capsys.readouterr().out
            assert status == 0, configured
            assert {role: role.read_bytes() for role in (analyst, cro)} == before
    guide = (project / "AGENTS.md").read_bytes()
    (project / "AGENTS.md").write_text("A person's own guide", encoding="utf-8")
    assert native_setup.main() == 0
    answered = json.loads(capsys.readouterr().out)
    if off_path != "source":
        assert answered["status"] == "LOCAL_DECLARATIONS_DIFFER"
        assert [one["file"] for one in answered["kept"]] == ["AGENTS.md"]
        assert (project / answered["kept"][0]["new"]).read_bytes() == guide
    assert (project / "AGENTS.md").read_text(encoding="utf-8") == "A person's own guide"
    if off_path == "source":
        return
    doctor = [
        native_setup.sys.executable,
        "-m",
        "alphalattice.interface.local_application.native_setup",
        "--project",
        str(project),
        "doctor",
    ]
    assert declaration.read_bytes() == foreign_bytes

    binding_path = project / ".codex/native-research.local.json"
    binding_path.parent.mkdir(exist_ok=True)
    binding_path.write_text("{", encoding="utf-8")
    monkeypatch.setattr(native_setup.sys, "argv", ["native", "doctor", "--host", host])
    assert native_setup.main() == 2
    refused = json.loads(capsys.readouterr().out)
    assert refused["reason"] == "native_bridge.binding_invalid"
    assert refused["next_commands"]["doctor"] == doctor
    assert binding_path.read_text(encoding="utf-8") == "{"


def test_installed_scaffolding_refuses_before_writing_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """requirement: a developer command never writes inside an installed distribution."""
    from alphalattice.capabilities.alpha_modeling import model_scaffold

    installed = tmp_path / "alphalattice/_runtime"
    monkeypatch.setattr(model_scaffold, "resolve_playpen_root", lambda _: installed)
    with pytest.raises(ValueError, match=r"model_extension\.editable_checkout_required"):
        model_scaffold.scaffold_model(tmp_path / "not-read.yaml")
    assert not installed.exists()
    words = cli_contract.client_refusal("model_extension.editable_checkout_required")
    assert "editable checkout" in words.detail and words.next_action


def test_the_bash_smoke_starts_the_git_bash_that_path_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """regression: process creation finds System32's WSL bash.exe before PATH (the hosted Windows
    runner has one); the smoke starts the bash PATH names and refuses the WSL launcher by name."""
    ticks = iter((0.0, 1.0, 2.0, 3.0))
    monkeypatch.setattr(
        wheel_smoke, "time", SimpleNamespace(monotonic=lambda: next(ticks)), raising=False
    )
    with pytest.raises(ValueError, match=r"wheel_smoke\.launch_timeout"):
        wheel_smoke.read_launch(SimpleNamespace(get=lambda **_: "still starting"), timeout=2)
    git_bash = str(tmp_path / "Git/usr/bin/bash.exe")
    monkeypatch.setattr(wheel_smoke.shutil, "which", lambda name: git_bash)
    assert wheel_smoke.shell_command(["alphalattice", "--help"], "bash")[0] == git_bash
    monkeypatch.setenv("SYSTEMROOT", str(tmp_path / "Windows"))
    launcher = str(tmp_path / "Windows/System32/bash.exe")
    monkeypatch.setattr(wheel_smoke.shutil, "which", lambda name: launcher)
    with pytest.raises(SystemExit, match="no Git Bash on PATH"):
        wheel_smoke.shell_command(["alphalattice", "--help"], "bash")

    # The smoke supplies a private data root and uses one bounded Host session.
    import io
    from contextlib import nullcontext

    calls, sessions = [], []

    class Session:
        def __init__(self, *, timeout, stop_scope):
            assert (timeout, stop_scope) == (300, "tree")
            self.sent = []
            sessions.append(self)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def start(self, command, **options):
            calls.append((command, options))
            return SimpleNamespace(
                stdin=io.StringIO(), stdout=io.StringIO(), wait=lambda timeout: 0
            )

        def send(self, data):
            self.sent.append(data)

        def close_input(self):
            pass

    def run(command, **options):
        calls.append((command, options))
        if "--help" in command:
            return SimpleNamespace(returncode=0, stdout="workspace serve")
        if "show" in command and not any("serve" in called for called, _ in calls):
            refusal = {  # the fresh workspace's read, before the Host serves
                "failure_code": "local_client.workspace_absent",
                "detail": "d",
                "next_action": "n",
            }
            return SimpleNamespace(returncode=2, stdout=json.dumps(refusal))
        return SimpleNamespace(returncode=0, stdout='{"outcome":"OK"}')

    response = SimpleNamespace(status=200, read=lambda: b'{"session":"fixture"}')
    opener = SimpleNamespace(open=lambda *args, **kwargs: nullcontext(response))
    monkeypatch.setattr(wheel_smoke.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(wheel_smoke.spawn, "run", run)
    monkeypatch.setattr(wheel_smoke.spawn, "InteractiveSession", Session)
    monkeypatch.setattr(
        wheel_smoke, "read_launch", lambda lines, **options: "http://127.0.0.1:1234/launch"
    )
    monkeypatch.setattr(wheel_smoke.urllib.request, "build_opener", lambda *args: opener)
    answer = wheel_smoke.smoke(["fixture"], cwd=tmp_path)
    assert answer["host_stop_exit"] == 0 and sessions[0].sent == ["stop\n"]
    assert all(
        Path(options["env"]["ALPHALATTICE_DATA_ROOT"]).is_relative_to(tmp_path)
        for _, options in calls
    )

    from tests._support.module_view import module_view

    def partial_fields(fields):
        if "cmdline" in fields:
            raise SystemError("command line unavailable")
        return {"cwd": str(tmp_path)}

    survivor = SimpleNamespace(pid=41, as_dict=partial_fields, is_running=lambda: True)
    monkeypatch.setattr(
        wheel_smoke,
        "psutil",
        module_view(
            wheel_smoke.psutil,
            process_iter=lambda: [survivor],
            wait_procs=lambda processes, timeout: ([], processes),
        ),
    )
    with pytest.raises(AssertionError, match=r"wheel_smoke\.detached_identity_unproved"):
        wheel_smoke.smoke(["fixture"], cwd=tmp_path, launch_workspace="owned")
    assert any(command[-2:] == ["host", "stop"] for command, _ in calls)

    # A command can finish after its Host has already exited. The lock names that Host
    # even when its process no longer appears in the teardown scan.
    def finished_host(command, **options):
        if command[-2:] == ["workspace", "show"]:
            lock = Path(options["env"]["ALPHALATTICE_DATA_ROOT"]) / "machine/host.lock"
            lock.parent.mkdir(parents=True, exist_ok=True)
            lock.write_text(f"pid {42 if lock.exists() else 41}, python", encoding="utf-8")
        if command[-2:] == ["host", "stop"]:
            return SimpleNamespace(
                returncode=4,
                stdout='{"failure_code":"local_client.service_not_running"}',
                stderr="",
            )
        return run(command, **options)

    gone, checked = True, []

    def pid_exists(pid):
        checked.append(pid)
        return not gone

    monkeypatch.setattr(wheel_smoke.spawn, "run", finished_host)
    monkeypatch.setattr(
        wheel_smoke,
        "psutil",
        module_view(wheel_smoke.psutil, process_iter=lambda: [], pid_exists=pid_exists),
    )
    reply = wheel_smoke.smoke(["fixture"], cwd=tmp_path, launch_workspace="owned")
    assert reply["stopped_workspace_show"] == "OK" and checked == [42]
    gone = False
    with pytest.raises(AssertionError, match=r"wheel_smoke\.detached_identity_unproved"):
        wheel_smoke.smoke(["fixture"], cwd=tmp_path, launch_workspace="owned")


@pytest.mark.proves("local_application.release_install_uses_verified_wheel_assets")
@pytest.mark.parametrize(
    ("case", "refusal"),
    [
        ("locked", None),
        ("lock-drift", "lock_mismatch"),
        ("retrieval-drift", "lock_mismatch"),
        ("asset-changed", "asset_mismatch"),
        ("export-changed", "lock_export_mismatch"),
        ("missing-requirement", "wheel_requirements_mismatch"),
        ("changed-optional-requirement", "wheel_requirements_mismatch"),
        ("missing-extra-declaration", "wheel_extras_mismatch"),
        ("override-through-active-extra", None),
        ("override-through-unselected-extra", "override_unneeded"),
        ("retained-override", "override_not_dropped"),
        ("unverified-platform", "platform_unverified"),
        ("missing-metadata-version", "wheel_metadata_invalid"),
        ("wrong-wheel-tag", "wheel_tag"),
    ],
    ids=lambda value: value if isinstance(value, str) else "pass",
)
def test_packaging_uses_the_wheel_lock_and_the_exact_installed_graph(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str, refusal: str | None
) -> None:
    """requirement: the release installer uses only assets verified against the embedded lock."""
    root, assets = tmp_path / "tree", tmp_path / "release"
    (root / "config").mkdir(parents=True)
    assets.mkdir()
    wheel = assets / "alphalattice-0.2.16-py3-none-any.whl"
    selection = "linux" if case == "override-through-unselected-extra" else "win32"
    lock = f"""[manifest]
overrides = [{{name = "hf-xet", marker = "python_full_version < '0'"}}]
[[package]]
name = "alphalattice"
version = "0.2.16"
dependencies = [{{name = "huggingface-hub"}}]
[package.optional-dependencies]
semantic = [{{name = "semantic-extra", extra = ["cache"]}}]
[package.metadata]
provides-extras = ["semantic"]
requires-dist = [
    {{name = "huggingface-hub", specifier = ">=1,<2"}},
    {{name = "semantic-extra", extras = ["cache"], marker = "extra == 'semantic'"}},
]
[[package]]
name = "semantic-extra"
version = "2.0"
[package.optional-dependencies]
cache = [{{name = "huggingface-hub", extra = ["files"], marker = "sys_platform == '{selection}'"}}]
[[package]]
name = "huggingface-hub"
version = "1.30.0"
""".encode()
    if case == "retained-override":
        lock += b'[[package]]\nname = "hf-xet"\n'
    retrieval = b"hf-xet==1.6.0\n"
    (root / "uv.lock").write_bytes(lock)
    (root / "config/requirements-retrieval.lock").write_bytes(retrieval)
    expected = (
        "huggingface-hub==1.30.0\nsemantic-extra==2.0; sys_platform == 'win32'\n"
        + retrieval.decode()
    )
    override = "hf-xet; python_version < '0'\n"
    with zipfile.ZipFile(wheel, "w") as package:
        version = "" if case == "missing-metadata-version" else "Version: 0.2.16\n"
        extra = "" if case == "missing-extra-declaration" else "Provides-Extra: semantic\n"
        base = "" if case == "missing-requirement" else "Requires-Dist: huggingface-hub<2,>=1\n"
        optional = (
            "semantic-extra" if case == "changed-optional-requirement" else "semantic-extra[cache]"
        )
        package.writestr(
            "alphalattice-0.2.16.dist-info/METADATA",
            f"Metadata-Version: 2.4\nName: alphalattice\n{version}{extra}{base}"
            f'Requires-Dist: {optional}; extra == "semantic"\n',
        )
        platform = "win_amd64" if case == "wrong-wheel-tag" else "any"
        package.writestr("alphalattice-0.2.16.dist-info/WHEEL", f"Tag: py3-none-{platform}\n")
        package.writestr("alphalattice/_runtime/uv.lock", lock)
        package.writestr("alphalattice/_runtime/config/requirements-retrieval.lock", retrieval)
        package.writestr(install_smoke.RUNTIME + "runtime-requirements.txt", expected)
        package.writestr(install_smoke.RUNTIME + "runtime-overrides.txt", override)
    if case in {"missing-metadata-version", "wrong-wheel-tag"}:
        with pytest.raises(ValueError, match=rf"install_smoke\.{refusal}"):
            install_smoke.write_sidecars(wheel, assets)
        assert set(assets.iterdir()) == {wheel}
        return
    install_smoke.write_sidecars(wheel, assets)
    manifest = json.loads((assets / install_smoke.RELEASE_MANIFEST).read_text(encoding="utf-8"))
    assert manifest["version"] == "0.2.16" and manifest["wheel"] == wheel.name
    assert manifest["sha256"] == {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in assets.iterdir()
        if path.name != install_smoke.RELEASE_MANIFEST
    }
    if case == "lock-drift":
        (root / "uv.lock").write_bytes(lock + b"# changed\n")
    if case == "retrieval-drift":
        (root / "config/requirements-retrieval.lock").write_bytes(retrieval + b"another==1\n")
    if case == "asset-changed":
        (assets / "alphalattice-runtime-overrides.txt").write_text("", encoding="utf-8")
    monkeypatch.setattr(install_smoke, "ROOT", root)
    host = "darwin" if case == "unverified-platform" else "win32"
    monkeypatch.setattr(
        install_smoke, "sys", SimpleNamespace(platform=host, executable="locked-python")
    )
    monkeypatch.setattr(install_smoke, "default_environment", lambda: {"sys_platform": "win32"})
    monkeypatch.setattr(
        wheel_build,
        "runtime_requirements",
        lambda root: "" if case == "export-changed" else expected,
    )
    monkeypatch.setattr(wheel_build, "runtime_overrides", lambda root: override)
    versions = {"alphalattice": "0.2.16", "huggingface-hub": "1.30.0", "semantic-extra": "2.0"}
    hub_requirement = (
        'hf-xet; extra == "files"' if case.startswith("override-through-") else "hf-xet"
    )
    calls = []
    folder = tmp_path / "fresh"

    def installed(command, cwd, **kwargs):
        calls.append(command)
        if command[0] == "uv":
            assert command[:5] == ["uv", "tool", "install", "--no-config", "--default-index"]
            assert command[5] == "https://pypi.org/simple" and wheel.as_uri() in command
            assert cwd == folder
            assert kwargs["env"]["UV_TOOL_DIR"] == str(folder / "u")
            assert kwargs["env"]["UV_TOOL_BIN_DIR"] == str(folder / "bin")
            assert command[-6:] == [
                "--with-requirements",
                (assets / "alphalattice-runtime-requirements.txt").as_uri(),
                "--constraints",
                (assets / "alphalattice-runtime-requirements.txt").as_uri(),
                "--overrides",
                (assets / "alphalattice-runtime-overrides.txt").as_uri(),
            ]
            return None
        assert cwd == folder
        assert command[0] == str(folder / "u/alphalattice/Scripts/python.exe")
        return SimpleNamespace(
            stdout=json.dumps(
                [
                    dict(
                        name=name,
                        version=version,
                        requires=[hub_requirement] if name == "huggingface-hub" else [],
                    )
                    for name, version in versions.items()
                ]
            )
        )

    monkeypatch.setattr(install_smoke, "run", installed)
    if refusal is not None:
        with pytest.raises(ValueError, match=rf"install_smoke\.{refusal}"):
            install_smoke.check_packaging(wheel, folder)
    else:
        try:
            report = install_smoke.check_packaging(wheel, folder)
        except ValueError as error:
            pytest.fail(str(error), pytrace=False)
        assert report["installed"] == versions and report["dropped"] == ["hf-xet"]
        assert report["unverified_platforms"] == ["macOS", "Linux"]
    pre_install = {
        "lock-drift",
        "retrieval-drift",
        "asset-changed",
        "export-changed",
        "missing-requirement",
        "changed-optional-requirement",
        "missing-extra-declaration",
        "retained-override",
        "unverified-platform",
    }
    assert len(calls) == (0 if case in pre_install else 2)


@pytest.mark.proves("local_application.release_build_records_one_wheel")
@pytest.mark.parametrize(
    ("existing", "built", "refusal"),
    [
        pytest.param(0, 1, None, id="one-build"),
        pytest.param(1, 0, "wheel_already_built", id="existing-wheel"),
        pytest.param(0, 2, "wheel_count", id="multiple-wheels"),
    ],
)
def test_ci_release_build_records_one_wheel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing: int, built: int, refusal: str | None
) -> None:
    """requirement: the release builder invokes uv once and records exactly one wheel."""
    output = tmp_path / "dist"
    output.mkdir()
    wheel = output / "alphalattice-0.2.16-py3-none-any.whl"
    if existing:
        wheel.touch()
    calls = []

    def build(command, cwd, *, env):
        assert command == [
            "uv",
            "build",
            "--offline",
            "--no-sources",
            "--wheel",
            "--out-dir",
            str(output),
        ]
        assert cwd == wheel_build.ROOT
        assert env[wheel_build.RELEASE_DESCRIPTION] == "1"
        calls.append("build")
        for number in range(built):
            (wheel if number == 0 else output / f"other-{number}.whl").touch()

    def record(wheel_path, folder, *, lock_root):
        assert (wheel_path, folder, lock_root) == (wheel, output, wheel_build.ROOT)
        calls.append("record")

    monkeypatch.setattr(install_smoke, "run", build)
    monkeypatch.setattr(install_smoke, "write_sidecars", record)
    if refusal:
        with pytest.raises(ValueError, match=rf"install_smoke\.{refusal}"):
            wheel_build.build_release(output)
        assert calls == ([] if existing else ["build"])
    else:
        assert wheel_build.build_release(output) == wheel
        assert calls == ["build", "record"]


@pytest.mark.proves("pipeline.release_modules_change_no_interpreter_state")
def test_the_release_modules_import_with_no_path_change_or_setuptools() -> None:
    """Graders and tests import install_smoke and wheel_build: a fresh interpreter's sys.path is
    unchanged and setuptools unloaded afterwards; only the build's command adds the checkout."""
    probe = (
        "import sys; before = list(sys.path); "
        "import scripts.release.install_smoke, scripts.release.wheel_build; "
        "print(sys.path == before, 'setuptools' in sys.modules)"
    )
    done = spawn.run(
        [sys.executable, "-c", probe],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
        stdin=subprocess.DEVNULL,
    )
    assert done.stdout.split() == ["True", "False"], done.stderr[-2000:]
