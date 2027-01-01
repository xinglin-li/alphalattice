"""A session that lists none of our roles is handed the call that starts a plain agent."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from alphalattice.interface.local_application import (
    client,
    goals,
    plain_agents,
    review_evidence,
    thin_cli,
)
from alphalattice.interface.local_application.cli_contract import agent_session
from alphalattice.interface.local_application.native_usage import SpawnTool
from alphalattice.kernel.config import (
    AGENT_HOSTS,
    PROJECT_DECLARATION_NAME,
    PROJECT_DECLARATION_SCHEMA,
    UNNAMED,
    Change,
    current,
    one_agent,
    process_override,
)

TEST_SOURCE = "src/alphalattice/interface/local_application/plain_agents.py"
ARGUMENTS = ("task_name", "fork_turns", "model", "reasoning_effort", "message", "agent_type")


@pytest.fixture(autouse=True)
def release(monkeypatch, tmp_path):
    """The release that serves the session, with each role's card and its pins."""
    monkeypatch.setattr(plain_agents, "resolve_playpen_root", lambda _: tmp_path)
    profiles = {
        "codex": SimpleNamespace(roles=".codex/agents", role_suffix=".toml", role_tools=None),
        "my-agent": SimpleNamespace(roles=".my-agent/roles", role_suffix=".md", role_tools={}),
    }
    monkeypatch.setattr(plain_agents, "native_profile", profiles.__getitem__)
    monkeypatch.setattr(plain_agents, "session_project", lambda _, host: tmp_path / host)
    monkeypatch.setattr(
        plain_agents,
        "role_pin",
        lambda root, host, role: {
            "role_model": "other-model" if host == "my-agent" else "small",
            "role_effort": "high",
        },
    )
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
    other = SpawnTool("", frozenset(ARGUMENTS), host="my-agent", name="start_helper")
    assert _dispatched(body, other)["next_command"] is None
    project_card = Path(release) / "my-agent" / ".my-agent" / "roles" / f"{role}.md"
    project_card.parent.mkdir(parents=True)
    project_card.write_text("# Helper instructions", encoding="utf-8")
    command = _dispatched(body, other)["next_command"]
    assert command.startswith("start_helper(")
    assert project_card.as_posix() in command
    assert "follow its instructions" in command
    assert 'model="other-model"' in command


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


@pytest.mark.proves("local_application.a_lone_agent_does_every_members_part")
@pytest.mark.parametrize(
    ("body", "says"),
    [
        ({"next_action": "DISPATCH_ANALYSTS"}, "take the folders of `analyst_packs` in order"),
        (
            {"next_action": "DISPATCH_CRO", "checkpoint": {"detail": "Start one."}},
            "review continue",
        ),
        ({"status": "AGENT_BUNDLE_READY"}, "before you open another member's bundle"),
        ({"status": "COMMITTEE_OPEN"}, None),
    ],
    ids=["analysts", "cro", "bundle", "committee"],
)
def test_a_part_handed_to_a_lone_agent_is_its_own_to_do(body: dict, says: str | None) -> None:
    """Each answer that hands a part out tells the one agent to do it; the committee's own words
    already do."""
    held = {"detail": "Start one fresh agent.", **body}
    told = plain_agents.own_part(held)
    if says is None:
        assert told == held
        return
    assert "yourself" in told["detail"] and says in told["detail"]
    assert told.get("checkpoint", {}).get("detail", told["detail"]) == told["detail"]


@pytest.mark.proves("local_application.a_lone_agent_does_every_members_part")
def test_an_apps_reader_is_started_by_the_call_its_file_declares() -> None:
    """An app with helpers starts one by its own call, beside which no advice on running and
    waiting stands, since no shell runs it; an app without has none to offer."""
    for host, app in AGENT_HOSTS.items():
        call = review_evidence.analyst_dispatch_invocation(host)
        for line, advised in ((call, False), ("alphalattice review continue", True)):
            answer = {"next_command": line}
            goals.launched(answer, host)
            assert ("next_command_launch" in answer) is advised, (host, line)
        assert (call is None) is one_agent(host) is (app.start_member is None)
        assert call is None or "alphalattice_evidence_analyst" in call


@pytest.mark.proves("local_application.a_lone_agent_does_every_members_part")
def test_an_app_the_launch_words_do_not_name_is_told_its_own_way() -> None:
    """Claude Code and Codex read the words they always had; any other app reads its file's, beside
    the first question too, which names no other app's wait."""
    asked = (goals.FIRST_USE_ASK_FIRST, goals.FIRST_USE_ON_HOME_NOW)
    for host, app in AGENT_HOSTS.items():
        told = goals.first_use_launch(host)
        beside = [goals.first_use_ask(words, host) for words in asked]
        if host in {"claude-code", "codex"}:
            assert told == goals.FIRST_USE_LAUNCH
            assert beside == [*asked]
        else:
            assert told.lower() == f"{app.follow}.".lower()
            assert all(words.endswith(told) and "Bash" not in words for words in beside)
    assert goals.first_use_launch(None) == goals.FIRST_USE_LAUNCH


@pytest.mark.proves("local_application.an_unnamed_agents_session_is_its_folders")
def test_an_agent_whose_app_names_no_session_is_known_by_the_folder_it_set_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every command from one set-up folder is one session's and another folder's is another's; a
    folder whose mark is not setup's own for this agent has none, and a session an app names stays
    that app's."""
    mark = Path(AGENT_HOSTS[UNNAMED].configuration).with_name(PROJECT_DECLARATION_NAME)
    own = {"schema": PROJECT_DECLARATION_SCHEMA, "host": UNNAMED}
    marks = {
        "one": json.dumps(own),
        "two": json.dumps(own),
        "another-app": json.dumps(own | {"host": "codex"}),
        "stale": json.dumps(own | {"schema": "alphalattice.native-project.v0"}),
        "malformed": "{",
    }
    for name, said in marks.items():
        (tmp_path / name / mark).parent.mkdir(parents=True)
        (tmp_path / name / mark).write_text(said, encoding="utf-8")
    (tmp_path / "one/inside").mkdir()
    named: dict[str, str | None] = {host.session_variable: None for host in AGENT_HOSTS.values()}

    def session(folder: str, **given: str) -> tuple[str, str] | None:
        monkeypatch.chdir(tmp_path / folder)
        with process_override(Change("a-shell", {**named, **given})):
            thin_cli.name_the_folders_session()
            return agent_session(current().public)

    one, two = session("one"), session("two")
    assert one is not None and two is not None
    assert one[0] == two[0] == UNNAMED and one != two
    assert session("one/inside") == one
    assert [session(name) for name in ("another-app", "stale", "malformed")] == [None] * 3
    assert session("one", CODEX_THREAD_ID="a-thread") == ("codex", "a-thread")
