"""Native binding reads only bounded session headers, never conversation usage."""

import json
import re
import tomllib
from dataclasses import asdict
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from alphalattice.interface.local_application import client, plain_agents
from alphalattice.interface.local_application.native_bridge import pin_differs
from alphalattice.interface.local_application.native_usage import ModelUsage
from alphalattice.kernel.config import Config, using

TEST_SOURCE = "src/alphalattice/interface/local_application/native_usage.py"


def test_a_codex_thread_names_its_spawn_in_its_first_record_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, native_host_services
) -> None:
    """A Codex thread names its spawn in its first record alone."""

    from alphalattice.interface.local_application import native_usage
    from alphalattice.interface.local_application.native_usage import codex_thread_spawn

    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    day = tmp_path / "sessions" / "2026" / "10" / "03"
    day.mkdir(parents=True)
    lead, child, other = (str(uuid4()) for _ in range(3))

    def rollout(thread: str, *records: dict[str, object]) -> None:
        name = f"rollout-2026-10-03T00-00-00-{thread}.jsonl"
        (day / name).write_text("".join(json.dumps(r) + "\n" for r in records), "utf-8")

    spawn = {"parent_thread_id": lead, "agent_role": "alphalattice_cro", "agent_path": "SECRET"}
    source = {"subagent": {"thread_spawn": spawn}}
    meta = {"id": child, "base_instructions": "SECRET", "source": source}
    rollout(child, {"type": "session_meta", "payload": meta}, {"payload": {"text": "SECRET"}})
    rollout(lead, {"type": "session_meta", "payload": {"id": lead, "source": "cli"}})
    found = codex_thread_spawn(child)
    assert found is not None
    assert asdict(found) == {"parent_thread_id": lead, "agent_role": "alphalattice_cro"}
    assert codex_thread_spawn(lead) is None and codex_thread_spawn(other) is None
    # A first record naming another thread is not this thread's.
    rollout(other, {"type": "session_meta", "payload": {**meta, "id": lead}})
    assert codex_thread_spawn(other) is None
    monkeypatch.setattr(native_usage, "FIRST_RECORD_BYTES", 64)
    assert codex_thread_spawn(child) is None


def _listed(*roles: str) -> dict[str, object]:
    """The record Codex writes with a session's tools, its subagent tool inside a namespace."""
    held = "".join(f"{role}: {{\nIts words.\n}}\n" for role in ("default", *roles))
    arguments = {
        "agent_type": {"type": "string", "description": f"Available roles:\n{held}"},
        **{name: {"type": "string"} for name in ("task_name", "message", "fork_turns", "model")},
    }
    spawn = {"name": "spawn_agent", "parameters": {"properties": arguments}}
    others = {"type": "namespace", "name": "functions", "tools": [{"name": "exec"}]}
    tools = [others, {"type": "namespace", "name": "collaboration", "tools": [spawn]}]
    return {"type": "response_item", "payload": {"type": "additional_tools", "tools": tools}}


SAID = {"type": "response_item", "payload": {"type": "message", "content": "SECRET"}}


def _turn(sandbox: object) -> dict[str, object]:
    return {"type": "turn_context", "payload": {"sandbox_policy": sandbox}}


@pytest.mark.proves("local_application.a_session_reads_its_own_subagent_tool")
@pytest.mark.parametrize(
    ("records", "reads_only"),
    [
        ([_listed(), *[SAID] * 8, _turn({"type": "read-only"})], True),
        ([_turn({"type": "workspace-write"}), _turn({"type": "read-only"})], False),
        ([_turn("read-only"), SAID], False),  # another shape
        ([SAID] * 16 + [_turn({"type": "read-only"})], False),  # past the opening
        ([], False),
    ],
    ids=["read-only", "writable", "another-shape", "past-the-opening", "empty"],
)
def test_a_codex_session_reads_the_sandbox_it_opened_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, records: list[Any], reads_only: bool
) -> None:
    """A session's first turn says whether it may only read; anything else is a writable one."""
    from alphalattice.interface.local_application.plain_agents import session_reads_only

    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "another-home"))
    day, thread = tmp_path / "sessions/2026/12/24", str(uuid4())
    day.mkdir(parents=True)
    lines = "".join(json.dumps(record) + "\n" for record in records)
    (day / f"rollout-2026-12-24T00-00-00-{thread}.jsonl").write_text(lines, encoding="utf-8")
    sent = {"CODEX_HOME": str(tmp_path), "CODEX_THREAD_ID": thread}
    assert session_reads_only(sent) is reads_only  # by the home the command itself runs with
    assert session_reads_only({**sent, "CODEX_THREAD_ID": str(uuid4())}) is False
    assert session_reads_only({"CLAUDE_CODE_SESSION_ID": thread}) is False


@pytest.mark.proves("local_application.a_session_reads_its_own_subagent_tool")
@pytest.mark.parametrize(
    ("records", "plain"),
    [
        ([_listed("alphalattice_cro"), SAID], False),
        ([_listed("alphalattice_committee_cro"), SAID], True),
        ([SAID, _listed()], False),
        ([{"type": "response_item", "payload": {"type": "additional_tools"}}, _listed()], False),
        ([], False),
    ],
    ids=("listed", "not-listed", "after-a-message", "no-subagent-tool", "no-list"),
)
def test_a_codex_answer_starts_a_plain_agent_only_where_the_sessions_own_tool_lists_no_role(
    tmp_path, monkeypatch, native_host_services, records, plain
):
    """The session's own rollout decides, read up to its first message; a session whose tool is
    not known is answered as before. The plain agent's card is the one this release ships."""
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    day, thread = tmp_path / "sessions" / "2026" / "10" / "03", str(uuid4())
    day.mkdir(parents=True)
    opening = [
        {"type": "session_meta", "payload": {"id": thread, "source": "cli"}},
        {"type": "event_msg", "payload": {"type": "task_started"}},
    ]
    (day / f"rollout-2026-10-03T00-00-00-{thread}.jsonl").write_text(
        "".join(json.dumps(record) + "\n" for record in [*opening, *records]), "utf-8"
    )
    body = {"next_action": "DISPATCH_CRO", "detail": "Start the CRO with its bundle."}
    with using(Config({"CODEX_HOME": str(tmp_path), "CODEX_THREAD_ID": thread})):
        session = client.agent_session(client.cli_invocation.environment())
        tool = plain_agents.session_tool(session)
        answer = plain_agents.plain_dispatch(body, client.handed_out(body), tool)
    if not plain:
        assert answer is body
        return
    (card,) = re.findall(r"First read (\S.*?) whole", answer["next_command"])
    shipped = tomllib.loads(Path(card).read_text("utf-8"))
    assert shipped["name"] == "alphalattice_cro" and shipped["developer_instructions"]
    assert f'model="{shipped["model"]}"' in answer["next_command"]
    assert "reasoning_effort" not in answer["next_command"]  # this tool takes none


@pytest.mark.parametrize(
    ("pins", "model", "efforts", "differs"),
    [
        (
            {"role_model": "claude-sonnet-5-5", "role_effort": "high"},
            "claude-sonnet-5-5",
            ("high",),
            [],
        ),
        ({"role_model": "claude-sonnet-5-5"}, "claude-sonnet-5", ("high",), ["model"]),
        ({"role_model": "sonnet"}, "claude-sonnet-5-5", ("high",), []),
        ({"role_model": "sonnet"}, "claude-opus-5-5", ("high",), ["model"]),
        ({"role_model": "gpt-6-luna", "role_effort": "xhigh"}, "gpt-6-luna", ("high",), ["effort"]),
        ({"role_model": "inherit", "role_effort": "inherit"}, "claude-opus-5-5", ("max",), []),
        ({}, "claude-opus-5-5", ("max",), []),
    ],
    ids=[
        "exact",
        "different-id",
        "matching-alias",
        "different-alias",
        "different-effort",
        "inherit",
        "unconfigured",
    ],
)
def test_a_reading_differs_from_its_card_by_an_exact_id_an_alias_or_an_effort(
    pins, model, efforts, differs
):
    reading = ModelUsage(model, efforts, 1, 1, 0, 0, 1, None, None)
    assert pin_differs(pins, reading) == differs
