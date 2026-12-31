"""Measure OpenCode's real first user-task request against the release MCP boot."""

import json
import os
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from typing import Any

from scripts.release.install_smoke import local_boot

from alphalattice.capabilities.domain_contracts import spawn

ROOT = Path(__file__).resolve().parents[2]
VERSION = "2.6.7"
FIVE = {"look", "compare", "relate", "foretell", "search_docs"}
QUESTION = "Reply with one short sentence."
GUIDE = ROOT / "AGENTS.md"
TRACE = ROOT / "tests/_support/opencode_mcp_clock.py"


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

    with HTTPServer(("127.0.0.1", 0), Model) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1"
        finally:
            server.shutdown()
            worker.join()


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


def record_opencode(tmp_path: Path, record_property) -> None:
    """A title request does not count. The app must already have tools/list when answering."""
    kit_path = os.environ.get("ALPHALATTICE_AGENT_APP_TEST_KIT")
    assert kit_path, "agent_app.test_kit_missing: set ALPHALATTICE_AGENT_APP_TEST_KIT"
    kit = Path(kit_path).resolve()
    app = kit / f"opencode-{VERSION}" / "opencode.exe"
    assert app.is_file(), f"agent_app.opencode_missing: {app}"
    (wheel,) = sorted(kit.glob("alphalattice-*.whl"))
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
    names = {tool["function"]["name"] for tool in agent.get("tools", [])}
    assert {f"alphalattice_{name}" for name in FIVE} <= names
    expected = GUIDE.read_text(encoding="utf-8").split("\n\n", 2)[1]
    paragraphs = [
        " ".join(message["content"].split())
        for message in agent["messages"]
        if isinstance(message["content"], str)
    ]
    assert any(" ".join(expected.split()) in paragraph for paragraph in paragraphs), (
        "The full where-to-ask paragraph is missing from the first agent request."
    )
