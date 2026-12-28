"""The person's word on a finished work reaches one app's session with its next answer."""

from __future__ import annotations

from contextlib import suppress
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from alphalattice.foundation.data_layer import work_words
from alphalattice.foundation.data_layer.history_runtime import opened_log
from alphalattice.interface.local_application import cli, client
from alphalattice.interface.local_application.cli_contract import PERSON_WORDS
from tests._support.portfolio_strategy_lab_fixtures import live  # noqa: F401
from tests.portfolio_strategy_lab.cli_support import _inprocess_cli

TEST_SOURCE = "src/alphalattice/interface/local_application/client.py"
SAID = "Too dear to trade."


def _given() -> str:
    """A word on a work of the open Host, by the work's id."""
    opened = opened_log()
    assert opened is not None
    log, workspace = opened
    work, person = str(uuid4()), ("person", "HUMAN")
    asked: dict[str, Any] = {"revision": "rev-1", "saw": None, "workspace": workspace}
    work_words.judge(log, work, "dropped", SAID, actor=person, **asked)
    return work


@pytest.mark.proves("local_application.the_persons_word_reaches_the_next_session")
def test_the_next_answer_of_an_apps_session_tells_it_once(live, monkeypatch, capsys) -> None:  # noqa: F811
    """A shell with no session takes none. The next command of a session prints it beside the
    owner's answer, and no later one of any session does."""
    work = _given()

    def answered(*line: str) -> dict[str, Any]:
        code, body, _ = _inprocess_cli(live.workspace, *line, capsys=capsys)
        assert code == 0, body
        return body

    for name in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID"):
        monkeypatch.delenv(name, raising=False)
    assert "person_review" not in answered("task", "list")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "session-1")
    told = answered("task", "list")
    assert [(one["id"], one["word"], one["said"]) for one in told["person_review"]["works"]] == [
        (work, "dropped", SAID)
    ]
    assert "person_review" not in told["data"]
    assert "person_review" not in answered("task", "list")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "session-2")
    assert "person_review" not in answered("task", "list")


@pytest.mark.proves("local_application.the_persons_word_reaches_the_next_session")
@pytest.mark.parametrize(
    ("line", "hears"),
    [
        (("task", "list"), True),
        (("activity", "wait", "--task", str(uuid4())), False),
        (("bundle", "submit", "--dir", "."), False),
        (("session", "unbind"), False),
    ],
    ids=["a-read", "a-wait", "a-helpers-answer", "a-helpers-binding"],
)
def test_only_a_command_whose_answer_its_session_reads_takes_a_word(
    line: tuple[str, ...], hears: bool, monkeypatch: Any, tmp_path: Path
) -> None:
    """A wait its app may cut short, and what a helper sends for its lead, declare none."""
    heard = list[bool]()
    monkeypatch.setattr(
        cli, "selected_command", lambda _form: heard.append(PERSON_WORDS.get() is not None)
    )
    monkeypatch.setattr(client, "run", lambda *_a, **_k: 0)
    with suppress(SystemExit):  # how the command itself ends is not asked here
        cli.main(["--workspace", str(tmp_path), *line], serve=lambda _: 99)
    assert set(heard) == {hears}
