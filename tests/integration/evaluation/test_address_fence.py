"""The fence's program refuses as an app starts it, and where it cannot start at all."""

import json
import subprocess

import pytest

from devtools.evaluation import address_fence as fence
from devtools.evaluation import place_fence, process_fence

TEST_SOURCE = "src/devtools/evaluation/address_fence.py"
WHO = "a.person" + "@mail.example.org"


def _listed(home):
    """Codex's answer about the hook it found in its home."""

    def ask(_way, _told):
        (group,) = json.loads((home / "hooks.json").read_bytes())["hooks"]["PreToolUse"]
        ours = {"key": "k", "currentHash": "h", "command": group["hooks"][0]["command"]}
        return {"data": [{"hooks": [ours]}]}

    return ask


@pytest.mark.proves("evaluation.the_address_fence_answers_as_an_app_starts_it")
def test_the_fence_refuses_through_the_shells_own_line_also_where_it_cannot_start(
    tmp_path, monkeypatch
):
    """The line Codex keeps, from a home whose path holds a space, read by the system's shell."""
    home = tmp_path / "a home"
    home.mkdir()

    def answer(call):
        fence.fence_codex(home, tmp_path, _listed(home))
        (group,) = json.loads((home / "hooks.json").read_bytes())["hooks"]["PreToolUse"]
        ran = subprocess.run(
            group["hooks"][0]["command"],
            shell=True,
            input=call.encode(),
            capture_output=True,
            timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        assert ran.returncode == 0
        return json.loads(ran.stdout)["hookSpecificOutput"] if ran.stdout.strip() else None

    held = json.dumps({"tool_input": {"command": f"curl -A {WHO} https://a.site"}})
    clean = json.dumps({"tool_input": {"command": "curl https://a.site"}})
    refused = {"hookEventName": "PreToolUse", "permissionDecision": "deny"}
    assert answer(held) == refused | {"permissionDecisionReason": fence.REFUSED}
    assert answer(clean) is None
    ends = {"tool_name": "Bash", "tool_input": {"command": "taskkill /F /IM python.exe"}}
    assert answer(json.dumps(ends)) == refused | {"permissionDecisionReason": process_fence.REFUSED}
    writes = {"tool_name": "Write", "tool_input": {"file_path": str(tmp_path.parent / "x.md")}}
    writes["cwd"] = str(tmp_path)
    for name in ("HOME", "USERPROFILE", "TEMP", "TMPDIR", "CLAUDE_PROJECT_DIR"):
        monkeypatch.setenv(name, str(tmp_path))
    assert answer(json.dumps(writes)) == refused | {"permissionDecisionReason": place_fence.REFUSED}
    assert answer("no call") == refused | {"permissionDecisionReason": fence.BROKEN}
    monkeypatch.setattr(fence.sys, "executable", "no-such-python")
    assert answer(clean) == refused | {"permissionDecisionReason": fence.BROKEN}
