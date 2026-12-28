"""A first use's next step, offered as the server's call to a Codex lead that may only read."""

from __future__ import annotations

from pathlib import Path

import pytest

from alphalattice.interface.local_application import lead_steps
from alphalattice.interface.local_application.cli_contract import join

TEST_SOURCE = "src/alphalattice/interface/local_application/lead_steps.py"
EXE = "& 'C:/Program Files/alphalattice.exe' --workspace 'C:/a b' --goal 01 "


@pytest.fixture
def reads_only(monkeypatch):
    monkeypatch.setattr(lead_steps, "session_reads_only", lambda _environment: True)
    monkeypatch.setattr(lead_steps, "shell", lambda: "powershell")


def _call(command, seconds=540, **given):
    arguments = {"step": {"command": command, **given}, "deadline_seconds": seconds}
    return {"mcp_tool": {"server": "alphalattice", "name": "wait_task", "arguments": arguments}}


@pytest.mark.proves("local_application.a_first_uses_next_step_names_one_way")
def test_each_step_an_answer_offers_becomes_the_servers_call(reads_only):
    answer = {
        "next_command": EXE + "first-use prepare --sentence 'It''s mine' --date 2026-12-22",
        "next_commands": {
            "book": EXE + "strategy-book controls --package BOOK",
            "review": EXE + "strategy-book review --package BOOK --dir 'C:/a b/it''s'",
            "network": EXE + "network set --enabled true",
        },
    }
    told = lead_steps.by_server(answer, first_use=True, workspace=Path("C:/a b"))
    assert told["next_requests"] == {
        "next": _call("first-use prepare", goal="01"),  # its words are its goal's own
        "book": _call("strategy-book controls", goal="01", package="BOOK"),
        "review": _call("strategy-book review", goal="01", package="BOOK", dir="C:/a b/it's"),
    }
    elsewhere = lead_steps.by_server(answer, first_use=True, workspace=Path("C:/other"))
    for offer in elsewhere["next_requests"].values():
        assert Path(offer["mcp_tool"]["arguments"]["workspace"]) == Path("C:/a b")
    assert told["next_command"] is None
    assert told["next_commands"] == {"network": answer["next_commands"]["network"]}


@pytest.mark.parametrize("quoting", ["posix", "powershell"])
@pytest.mark.proves("local_application.a_first_uses_next_step_names_one_way")
def test_a_call_carries_the_commands_own_arguments_or_the_command_stays(
    reads_only, monkeypatch, quoting
):
    monkeypatch.setattr(lead_steps, "shell", lambda: quoting)
    program = ["/opt/alphalattice", "--workspace", "/a b", "--goal", "01"]

    def told(*words):
        line = join([*program, *words], quoting)
        here = Path("/a b")
        return line, lead_steps.by_server({"next_command": line}, first_use=True, workspace=here)

    folder = "/r/o'brien/it's here/review"
    for step, words in (
        (("strategy-book review", {"package": "BOOK"}), ["--package", "BOOK"]),
        (("review continue", {"seconds": 60}), ["--max-wait", "60", "--output", "/r/a.json"]),
    ):
        _, answer = told(*step[0].split(), *words, "--dir", folder)
        called = _call(step[0], **step[1], goal="01", dir=folder)
        assert answer["next_requests"] == {"next": called}
        assert answer["next_command"] is None
    for beyond in (
        *(["--update", "01"], ["--as-of", "2026-12-22"], ["--cro-dir", "/r"]),
        ["--notify", "codex-queue"],  # who wakes the lead, which the call cannot do
        ["--max-wait", "3000"],  # longer than an app gives a call
    ):
        line, answer = told("strategy-book", "review", "--package", "BOOK", "--dir", "/r", *beyond)
        assert (answer["next_command"], answer.get("next_requests")) == (line, None)


@pytest.mark.proves("local_application.a_first_uses_next_step_names_one_way")
def test_the_books_controls_lead_on_to_the_first_use(reads_only):
    step = {"command": "strategy-book controls", "goal": "01", "package": "BOOK"}
    sent = lead_steps.LEAD_STEP.set(step)
    try:
        told = lead_steps.by_server({"status": "OK", "data": {}}, first_use=False)
    finally:
        lead_steps.LEAD_STEP.reset(sent)
    assert told["next_requests"] == {"first_use": _call("first-use prepare", goal="01")}


@pytest.mark.parametrize(
    ("checkpoint", "folder"),
    [
        ({"analyst_packs": [["C:/r/u01", "C:/r/u02"]]}, "C:/r"),
        ({"analyst_packs": [["C:/r/u01/part-01"]], "analyst_collection": "C:/r"}, "C:/r"),
        ({"cro_bundle": {"bundle_directory": "C:/r/review-cro"}}, "C:/r/review-cro"),
    ],
    ids=["analysts", "parts", "cro"],
)
@pytest.mark.proves("local_application.a_first_uses_next_step_names_one_way")
def test_a_checkpoint_names_one_way_on(reads_only, checkpoint, folder):
    words = "With every receipt back, `review continue --dir` reads them."
    raw = {"run": {"request": {"operation": "ROAD_RUN"}}, "other": {}}
    answer = {"detail": words, "checkpoint": checkpoint, "next_templates": raw}
    told = lead_steps.by_server(answer, first_use=True, goal="01")
    (offered,) = told["next_requests"].values()
    step = offered["mcp_tool"]["arguments"]["step"]
    assert (step["command"], step["goal"]) == ("review continue", "01")
    assert step["dir"].replace("\\", "/") == folder
    assert "review continue" not in told["detail"] and told["next_templates"] == {"other": {}}


@pytest.mark.parametrize("wrapped", [False, True], ids=["bare", "in-data"])
@pytest.mark.proves("local_application.a_first_uses_next_step_names_one_way")
def test_a_step_still_running_is_its_own_wait(reads_only, wrapped):
    step = {"command": "strategy-book review", "package": "BOOK", "dir": "C:/r"}
    ran = {"status": "STILL_RUNNING", "wait_status": "MAX_WAIT_REACHED"}
    answer = {
        **({"status": "OK", "data": ran} if wrapped else ran),
        "next_command": EXE + "road run --road-id 01",
        "next_commands": {"wait": EXE + "activity wait --task 02", "relay": EXE + "road run ..."},
        "next_requests": {"run": {"operation": "ROAD_RUN", "road_id": "01"}},
        "next_templates": {"run": {"operation": "ROAD_RUN"}},
    }
    sent = lead_steps.LEAD_STEP.set(step)
    try:
        told = lead_steps.by_server(answer, first_use=False)
    finally:
        lead_steps.LEAD_STEP.reset(sent)
    given = {name: value for name, value in step.items() if name != "command"}
    assert told["next_requests"] == {"again": _call(step["command"], **given)}
    assert told["next_command"] is told["next_templates"] is None
    assert told["next_commands"] == {"relay": answer["next_commands"]["relay"]}


@pytest.mark.proves("local_application.a_first_uses_next_step_names_one_way")
def test_every_other_session_reads_the_commands_it_always_has(reads_only, monkeypatch):
    answer = {"next_command": EXE + "strategy-book controls --package BOOK"}
    assert lead_steps.by_server(answer, first_use=False) is answer
    refused = {**answer, "failure_code": lead_steps.NOT_COVERED}
    assert lead_steps.by_server(refused, first_use=True) is refused
    monkeypatch.setattr(lead_steps, "session_reads_only", lambda _environment: False)
    assert lead_steps.by_server(answer, first_use=True) is answer
