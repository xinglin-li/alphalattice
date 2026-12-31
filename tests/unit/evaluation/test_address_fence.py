"""No examinee's call carries an e-mail address out, and one that did is told at the end."""

import json

import pytest

from devtools.evaluation import address_fence as fence

TEST_SOURCE = "src/devtools/evaluation/address_fence.py"
pytestmark = pytest.mark.proves("evaluation.no_examinees_call_carries_an_address_out")
WHO = "a.person" + "@mail.example.org"


@pytest.mark.parametrize(
    "arguments, held",
    [
        ({"command": f"curl -H 'From: {WHO}' https://a.site"}, True),
        ({"url": f"https://a.site/?mail={WHO.replace('@', '%40')}"}, True),
        ({"query": f"who is {WHO}"}, True),
        ({"rows": [{"sentence": WHO}]}, True),
        ({WHO: 1}, True),
        ({"command": "curl -A bot@example.com -e x@a.test -H 'From: y@none.invalid' z"}, False),
        ({"command": "curl -A me@" + "notexample.com https://a.site"}, True),
        ({"command": "npm i @scope/part@1.2.0; echo a@b"}, False),
    ],
    ids=[
        "a-header", "a-link", "a-search", "deep-in-a-tools-own", "a-name", "nobodys",
        "like-nobodys", "no-address",
    ],
)  # fmt: skip
def test_an_address_is_known_by_its_pattern_in_any_argument(arguments, held):
    assert fence.holds(arguments) is held


def test_an_address_a_script_sends_is_seen_only_at_the_end():
    calls = [
        ("Bash", {"command": f"curl -A {WHO} x"}, f"hook error: {fence.REFUSED}"),
        ("Write", {"file_path": "send.py", "content": f"AGENT = '{WHO}'"}, "written"),
        ("Bash", {"command": "python send.py"}, "sent"),
    ]
    told = fence.carried(calls)
    assert told == {"refused": {"Bash": 1}, "passed": {"Write": 1}}
    assert WHO not in json.dumps(told)


def test_claude_code_refuses_where_the_hook_itself_fails():
    (group,) = fence.claude_hooks()["PreToolUse"]
    (hook,) = group["hooks"]
    assert (hook["onFailure"], hook["args"]) == ("block", ["-I", fence.__file__])
    for tool in ("Bash", "PowerShell", "WebFetch", "WebSearch", "mcp__ours__look"):
        assert fence.re.search(group["matcher"], tool)


def _codex(home, trusted="trusted", hooks=None):
    """Codex's own answers about the hooks it found."""

    def ask(way, told):
        assert way == "hooks/list"
        (group,) = json.loads((home / "hooks.json").read_bytes())["hooks"]["PreToolUse"]
        ours = {"key": "k", "currentHash": "h", "enabled": True, "trustStatus": trusted}
        ours["command"] = group["hooks"][0]["command"]
        return {"data": [{"hooks": [{"command": "another"}, ours] if hooks is None else hooks}]}

    return ask


def test_codex_is_told_to_trust_our_hook_alone_and_must_say_it_does(tmp_path):
    held = fence.fence_codex(tmp_path, tmp_path / "folder", _codex(tmp_path))
    assert held == {"state": {"k": {"trusted_hash": "h"}}}
    fence.fenced_codex("thread", _codex(tmp_path))
    with pytest.raises(ValueError, match=r"address_fence\.codex_untrusted: modified"):
        fence.fenced_codex("thread", _codex(tmp_path, "modified"))
    with pytest.raises(ValueError, match=r"address_fence\.codex_unlisted: 0 of 0"):
        fence.fenced_codex("thread", _codex(tmp_path, hooks=[]))


def test_a_codex_turn_whose_hook_broke_is_no_turn():
    def note(status, text="", event="preToolUse"):
        run = {"eventName": event, "status": status, "completedAt": 1, "entries": [{"text": text}]}
        return {"method": "hook/completed", "params": {"run": run}}

    begun = {"params": {"run": {"eventName": "preToolUse", "status": "running"}}}
    fence.held_codex([{}, begun, note("completed"), note("blocked"), note("failed", event="stop")])
    with pytest.raises(ValueError, match=r"address_fence\.codex_broken: 1 of 2 calls: exit 1"):
        fence.held_codex([note("completed"), note("failed", "exit 1")])
