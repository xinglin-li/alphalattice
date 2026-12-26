"""A session that lists none of our roles is handed the call that starts a plain agent."""

from types import SimpleNamespace

import pytest

from alphalattice.interface.local_application import client, goals, plain_agents
from alphalattice.interface.local_application.native_usage import SpawnTool

TEST_SOURCE = "src/alphalattice/interface/local_application/plain_agents.py"
ARGUMENTS = ("task_name", "fork_turns", "model", "reasoning_effort", "message", "agent_type")


@pytest.fixture(autouse=True)
def release(monkeypatch, tmp_path):
    """The release that serves the session, with each role's card and its pins."""
    monkeypatch.setattr(plain_agents, "resolve_playpen_root", lambda _: tmp_path)
    profile = SimpleNamespace(roles=".codex/agents", role_suffix=".toml")
    monkeypatch.setattr(plain_agents, "native_profile", lambda _: profile)
    pins = {"role_model": "small", "role_effort": "high"}
    monkeypatch.setattr(plain_agents, "role_pin", lambda root, host, role: pins)
    return tmp_path.as_posix()


def _dispatched(body, tool):
    """The answer as the CLI gives it: the step it hands out, then this session's call."""
    return plain_agents.plain_dispatch(body, client.handed_out(body), tool)


def _tool(*roles, arguments=ARGUMENTS):
    words = "".join(f"{role}: {{\nIts words.\n}}\n" for role in ("default", *roles))
    return SpawnTool(f"Available roles:\n{words}", frozenset(arguments))


@pytest.mark.proves("local_application.a_session_without_our_roles_starts_plain_agents")
@pytest.mark.parametrize(
    ("body", "role", "assigned"),
    [
        (
            {"next_action": "DISPATCH_ANALYSTS", "detail": "One a pack.", "next_command": "typed"},
            "alphalattice_evidence_analyst",
            "<pack assignment>",
        ),
        (
            {"next_action": "DISPATCH_CRO"},
            "alphalattice_cro",
            "<bundle path and answer file>",
        ),
        (
            {
                "status": "AGENT_BUNDLE_READY",
                "agent_role": "CRO",
                "agent_type": "alphalattice_committee_cro",
            },
            "alphalattice_committee_cro",
            "<bundle path and answer file>",
        ),
        (
            {"status": "AGENT_BUNDLE_READY", "agent_role": "FACTOR"},
            "alphalattice_factor",
            "<bundle path and answer file>",
        ),
    ],
    ids=("analysts", "review-cro", "committee-seat", "stage-role"),
)
def test_a_bundle_goes_to_the_listed_role_or_to_a_plain_agent_on_its_card(
    release, body, role, assigned
):
    """The same bundle in both sessions: the listed role's answer is unchanged, and the other
    names the role's own card before the assignment, with the card's model."""
    assert _dispatched(body, _tool(role)) is body
    assert _dispatched(body, None) is body  # a session whose tools are not known
    plain = _dispatched(body, _tool("alphalattice_other"))
    assert plain["next_command"] == (
        f'spawn_agent(task_name="{role.removeprefix("alphalattice_")}_<n>", fork_turns="none", '
        f'model="small", reasoning_effort="high", message="You are {role}. First read '
        f"{release}/.codex/agents/{role}.toml whole and follow its developer_instructions as "
        f'your own; if you cannot read it, say so and stop. Then: {assigned}")'
    )
    assert plain["detail"].endswith(body.get("detail", "")) and f"`{role}`" in plain["detail"]
    kept = ("detail", "next_command")
    assert {k: v for k, v in plain.items() if k not in kept} == {
        k: v for k, v in body.items() if k not in kept
    }
    assert "in one line" not in plain["detail"]


@pytest.mark.proves("local_application.a_session_without_our_roles_starts_plain_agents")
def test_a_tool_that_takes_no_model_has_it_said_before_the_first_agent():
    """The session's own model reads then, so the person is told once, before the first."""
    tool = _tool(arguments=("task_name", "fork_turns", "message"))
    answer = _dispatched({"next_action": "DISPATCH_CRO"}, tool)
    assert "model=" not in answer["next_command"] and "effort" not in answer["next_command"]
    assert "in place of small" in answer["detail"] and "in one line" in answer["detail"]


@pytest.mark.proves("local_application.a_session_without_our_roles_starts_plain_agents")
def test_an_opened_committee_sends_a_session_without_our_roles_to_its_bundle_answers():
    """Its members' calls are in their bundle answers, so the step that names them stops no one."""
    opened = {
        "next_action": "START_THE_MEMBERS_THEN_SEND_YOUR_STANCE",
        "detail": "If the named agent is unavailable, stop.",
    }
    assert _dispatched(opened, _tool("alphalattice_committee_cro")) is opened
    plain = _dispatched(opened, _tool())
    assert plain["detail"].startswith("This session lists none of our roles, and none is")
    assert "next_command" not in plain
    assert client.handed_out({"next_action": "READ_EACH_BUNDLE_HERE"}) is None


@pytest.mark.proves("local_application.a_session_without_our_roles_starts_plain_agents")
@pytest.mark.parametrize(
    ("plain", "unavailable", "said"),
    [
        (False, "STOP_BEFORE_ROLE", "stop here without filing its answer"),
        (True, "START_A_PLAIN_AGENT", "`next_command` of the answer that hands out its bundle"),
    ],
    ids=("listed-or-not-known", "not-listed"),
)
def test_a_first_use_stops_before_a_role_only_where_no_plain_agent_takes_it(
    plain, unavailable, said
):
    """The step that needs a role says what this session does without it."""
    road = (("cro", ("review", "continue"), "Reads the CRO's answer."),)
    asks = goals.first_use_asks((), road, roles={"cro": ("alphalattice_cro",)}, plain=plain)
    checkpoint = asks["road"][0]["role_checkpoint"]
    assert checkpoint["required_roles"] == ["alphalattice_cro"]
    assert checkpoint["on_unavailable"] == unavailable and said in checkpoint["detail"]
