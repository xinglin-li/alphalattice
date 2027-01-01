"""Run the deliberate Windows release witness against its revision-bound kit."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import Any

from scripts.release.install_smoke import local_boot, sha256
from scripts.release.wheel_bundle import SIDECARS, release_bundle

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.kernel.config import maintainer_entry

ROOT = Path(__file__).resolve().parents[2]
VERSION = "2.6.7"
FIVE = {"look", "compare", "relate", "foretell", "search_docs"}
QUESTION = "Reply with one short sentence."
GUIDE = ROOT / "AGENTS.md"
APP_PROFILES = ROOT / "src/alphalattice/control/product_host/plugins/agent_apps"
APP_BUILDS = ROOT / "docs/site/agent-apps.json"
WHERE_TO_ASK = "## Where to find out how"
TRACE = ROOT / "tests/_support/opencode_mcp_clock.py"


def where_to_ask() -> str:
    """The guide's whole section on where to ask, by its heading, as one line of words."""
    _, heading, rest = GUIDE.read_text(encoding="utf-8").partition(f"\n{WHERE_TO_ASK}\n")
    if not heading:
        raise ValueError(f"agent_app.guide_section_missing: {GUIDE.name} has no '{WHERE_TO_ASK}'")
    return " ".join(f"{WHERE_TO_ASK}\n{rest.partition(chr(10) + '## ')[0]}".split())


def declared_route(app: str) -> str:
    """Read the native app or its launcher from the shipped declarations."""
    path = APP_PROFILES / f"{app}.json"
    if path.is_file():
        row = json.loads(path.read_bytes())
    else:
        row = json.loads(APP_BUILDS.read_bytes())[app]
    route: str = row["first_request"]["tools"]
    return route


def expects_product_tools(app: str, launch: str = "default", launched_app: str = "") -> bool:
    """Decide tool presence for the route used by a particular recorded request."""
    route = declared_route(app)
    if route == "underlying" and launched_app:
        route = declared_route(launched_app)
    if route not in {"automatic", "absent", "release_boot", "explicit"}:
        raise ValueError(f"agent_app.tools_unmeasured: {app} ({route})")
    return route == "automatic" or route == launch


@contextmanager
def model_recorder(requests: list[tuple[int, dict[str, Any]]]):
    class Model(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != "/v1/chat/completions":
                self.send_error(404)
                return
            at = time.monotonic_ns()
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((at, request))
            delta = {"role": "assistant", "content": "The recorder received the request."}
            choice = {"index": 0, "delta": delta, "finish_reason": None}
            chunk = {
                "id": "recorder",
                "object": "chat.completion.chunk",
                "model": "recorder",
                "created": 1,
                "choices": [choice],
            }
            stop = {**chunk, "choices": [{**choice, "delta": {}, "finish_reason": "stop"}]}
            body = "".join(f"data: {json.dumps(event)}\n\n" for event in (chunk, stop))
            payload = (body + "data: [DONE]\n\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    with ThreadingHTTPServer(("127.0.0.1", 0), Model) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1"
        finally:
            server.shutdown()
            worker.join(timeout=5)
            if worker.is_alive():
                raise RuntimeError("agent_app.recorder_did_not_stop")


def isolated_home(scratch: Path, base_url: str, uv: str) -> dict[str, str]:
    platform = {"SYSTEMROOT", "WINDIR", "PATH", "COMSPEC", "PATHEXT"}
    env = {key: value for key, value in os.environ.items() if key.upper() in platform}
    for key in (
        "HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "TMP",
        "TEMP",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
        "XDG_STATE_HOME",
        "ALPHALATTICE_DATA_ROOT",
        "ALPHALATTICE_BACKUP_ROOT",
        "ALPHALATTICE_CACHE_ROOT",
        "ALPHALATTICE_MODEL_STORE",
    ):
        path = scratch / key.lower()
        path.mkdir()
        env[key] = str(path)
    env.update(
        {
            "UV": uv,
            "UV_CACHE_DIR": str(scratch / "uv-cache"),
            "UV_OFFLINE": "1",
            "UV_PYTHON_DOWNLOADS": "never",
            "OPENCODE_DISABLE_MODELS_FETCH": "1",
            "OPENCODE_DISABLE_AUTOUPDATE": "1",
            "NO_PROXY": "localhost,127.0.0.1",
            "HTTP_PROXY": "http://127.0.0.1:1",
            "HTTPS_PROXY": "http://127.0.0.1:1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "OPENCODE_CONFIG_CONTENT": json.dumps(
                {
                    "autoupdate": False,
                    "providers": {
                        "recorder": {
                            "package": "@opencode/ai/providers/openai-compatible",
                            "settings": {"baseURL": base_url},
                            "models": {"recorder": {"name": "Recorder"}},
                        }
                    },
                }
            ),
        }
    )
    return env


def frames(path: Path) -> list[tuple[int, dict[str, Any]]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def record_opencode(
    tmp_path: Path, kit: Path, wheel: Path, record_property: Callable[[str, str], None]
) -> None:
    """Measure the tools/list reply against the first answer request."""
    app = kit / f"opencode-{VERSION}" / "opencode.exe"
    assert app.is_file(), f"agent_app.opencode_missing: {app}"
    uv = shutil.which("uv")
    assert uv is not None, "agent_app.uv_missing"
    project = tmp_path / "project"
    config = project / ".opencode" / "opencode.json"
    config.parent.mkdir(parents=True)
    shutil.copyfile(GUIDE, project / "AGENTS.md")
    boot = local_boot(wheel)
    args = boot["args"]
    assert isinstance(args, list)
    program = [sys.executable, "-I", str(TRACE), str(tmp_path), *args[args.index("-c") + 1 :]]
    config.write_text(
        json.dumps(
            {
                "mcp": {
                    "servers": {
                        "alphalattice": {
                            "type": "local",
                            "codemode": False,
                            "command": program,
                        }
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    requests: list[tuple[int, dict[str, Any]]] = []
    with model_recorder(requests) as url:
        env = isolated_home(tmp_path, url, uv)
        version = (
            spawn.run(
                [str(app), "--version"],
                cwd=project,
                env=env,
                capture_output=True,
                timeout=10,
                check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            .stdout.decode()
            .strip()
        )
        assert version == f"opencode v{VERSION}", version
        run = spawn.run(
            [str(app), "run", "--model", "recorder/recorder", "--format", "json", QUESTION],
            cwd=project,
            env=env,
            capture_output=True,
            timeout=45,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    (tmp_path / "model-requests.json").write_text(json.dumps(requests), encoding="utf-8")
    assert run.returncode == 0, run.stderr.decode(errors="replace")
    agent_at, agent = next(
        (at, body)
        for at, body in requests
        if any(message.get("content") == QUESTION for message in body["messages"])
    )
    sent = frames(tmp_path / "from-app.jsonl")
    replies = frames(tmp_path / "from-server.jsonl")
    discover_at = sent[0][0]
    keys = {frame["id"] for _, frame in sent if frame.get("method") == "tools/list"}
    (list_at,) = [at for at, frame in replies if frame.get("id") in keys]
    offset_ms = (list_at - agent_at) / 1e6
    record_property("opencode_tools_list_offset_ms", f"{offset_ms:.3f}")
    record_property("opencode_boot_discover_to_list_ms", f"{(list_at - discover_at) / 1e6:.3f}")
    assert offset_ms < 0, f"tools/list arrived {offset_ms:.3f} ms after the first agent request"
    names = {
        name.removeprefix("alphalattice_")
        for tool in agent.get("tools", [])
        if (name := tool["function"]["name"]).startswith("alphalattice_")
    }
    if expects_product_tools("opencode", "release_boot"):
        assert names >= FIVE, sorted(names)
    else:
        assert not names, sorted(names)
    expected = where_to_ask()
    paragraphs = [
        " ".join(message["content"].split())
        for message in agent["messages"]
        if isinstance(message["content"], str)
    ]
    assert any(expected in paragraph for paragraph in paragraphs), (
        "The whole section on where to ask is missing from the first agent request."
    )


def wheel_at_revision(kit: Path, head: str) -> Path:
    """Refuse a kit for another source before starting any app."""
    receipt = json.loads((kit / "release.json").read_bytes())
    if receipt["source_commit"] != head:
        raise ValueError(
            f"agent_app.wheel_source_mismatch: {receipt['source_commit']} expected {head}"
        )
    (wheel,) = (
        path
        for path in kit.iterdir()
        if path.name.startswith("alphalattice-") and path.suffix == ".whl"
    )
    checksums = (kit / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    if f"{sha256(wheel.read_bytes())} *{wheel.name}" not in checksums:
        raise ValueError(f"agent_app.wheel_checksum_mismatch: {wheel.name}")
    embedded, _, _ = release_bundle(wheel)
    for name in SIDECARS:
        asset = f"alphalattice-{name}"
        if (kit / asset).read_bytes() != embedded[asset]:
            raise ValueError(f"agent_app.runtime_asset_mismatch: {asset}")
    return wheel


def request_text(body: Any) -> Iterator[str]:
    """Visit the text content in the model protocol's input."""
    if isinstance(body, str):
        yield body
    elif isinstance(body, list):
        for item in body:
            yield from request_text(item)
    elif isinstance(body, dict):
        for item in body.values():
            yield from request_text(item)


def offered_tools(body: dict[str, Any]) -> set[str]:
    """Read AlphaLattice tool names in native or namespace form."""
    names: set[str] = set()
    for tool in body.get("tools", ()):
        name = tool.get("name", tool.get("function", {}).get("name", ""))
        if name == "mcp__alphalattice" and tool.get("type") == "namespace":
            names.update(one["name"] for one in tool["tools"])
        elif name.startswith("mcp__alphalattice__"):
            names.add(name.removeprefix("mcp__alphalattice__"))
    return names


def check_kit_requests(kit: Path) -> dict[str, list[str]]:
    """Verify the other native apps' first requests recorded for this kit."""
    guide = where_to_ask()
    reports = {}
    for route, app, launch, launched_app in (
        ("codex", "codex", "default", ""),
        ("orca-codex", "orca", "default", "codex"),
        ("claude-code", "claude-code", "default", ""),
        ("deepseek-harness", "deepseek-harness", "default", ""),
        ("deepseek-harness-mcp", "deepseek-harness", "explicit", ""),
    ):
        mcp = expects_product_tools(app, launch, launched_app)
        path = kit / "requests" / f"{route}.json"
        request = json.loads(path.read_bytes())
        messages = (request.get(field) for field in ("input", "instructions", "messages", "system"))
        if not any(
            guide in " ".join(text.split()) for part in messages for text in request_text(part)
        ):
            raise ValueError(f"agent_app.guide_missing: {path}")
        names = offered_tools(request)
        if (mcp and not names >= FIVE) or (not mcp and names):
            raise ValueError(f"agent_app.tools_differ: {path}: {sorted(names)}")
        reports[route] = sorted(names)
    return reports


@maintainer_entry
def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kit", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    head = spawn.check_output(
        ["git", "rev-parse", "--verify", "HEAD"],
        cwd=ROOT,
        encoding="utf-8",
        timeout=10,
    ).strip()
    kit = args.kit.resolve()
    wheel = wheel_at_revision(kit, head)
    reports = check_kit_requests(kit)
    args.out.mkdir()
    clock: dict[str, str] = {}
    record_opencode(args.out.resolve(), kit, wheel, clock.__setitem__)
    report = {"source": head, "opencode": clock, "other_apps": reports}
    (args.out / "first-request-receipt.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
