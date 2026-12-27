"""A folder made for one task is known by what made it, and the person is told once."""

from __future__ import annotations

from pathlib import Path

import pytest

from alphalattice.interface.local_application.goals import first_use_asks
from alphalattice.interface.local_application.questions import person_question
from alphalattice.interface.local_application.task_folder import (
    goes_with_its_task,
    lasting_folder,
)

TEST_SOURCE = "src/alphalattice/interface/local_application/task_folder.py"
MARK = ".orca-task-folder.json"


@pytest.mark.proves("local_application.a_tasks_folder_is_told_before_it_is_used")
@pytest.mark.parametrize(
    ("files", "lasting"),
    [
        ({}, None),
        ({".git/HEAD": "ref"}, None),
        ({".git": "gitdir: ../main/.git/modules/opened"}, None),
        ({".git": "gitdir: ../main/.git/worktrees/a"}, "main"),
        ({".git": "gitdir: ../main/.git/worktrees/a", "in/.git": "gitdir: gone"}, "main"),
        ({".git": "gitdir: ../bare.git/worktrees/a"}, "home/alphalattice"),
        ({MARK: "{}", "in/.git/HEAD": "ref"}, "home/alphalattice"),
    ],
    ids=["plain", "checkout", "submodule", "worktree", "submodule-of-one", "bare", "orca"],
)
def test_a_folder_made_for_a_task_names_a_lasting_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, files: dict[str, str], lasting: str | None
) -> None:
    """A linked worktree names its repository's checkout; a bare one's, and a folder Orca marks,
    one in the person's home. Any other says nothing, and the workspace need not exist yet."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    linked = {f"{one}/worktrees/a/commondir": "../.." for one in ("main/.git", "bare.git")}
    for name, text in ({f"opened/{one}": text for one, text in files.items()} | linked).items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(f"{text}\n", encoding="utf-8")
    opened, workspace = tmp_path / "opened", tmp_path / "opened/in/workspaces/mine"
    places = [one for one in (workspace, *workspace.parents) if one.is_relative_to(opened)]
    assert lasting_folder(places) == (None if lasting is None else tmp_path / lasting)
    if lasting is not None:
        said = goes_with_its_task(workspace)
        assert said is not None and [*said] == ["en", "zh-CN"]
        assert all(str(tmp_path / lasting) in words for words in said.values())


@pytest.mark.proves("local_application.a_tasks_folder_is_told_before_it_is_used")
def test_the_opening_says_it_once_where_the_question_is_asked() -> None:
    """Before the question's words in each language, its relay unchanged; where the Workbench asks
    it, among what is told first."""
    folder = {"en": "It goes.", "zh-CN": "\u4f1a\u5220\u9664\u3002"}
    question = person_question("network.daily_updates") | {"question_id": "one"}
    (plain,) = first_use_asks((), (), [question])["ask_now"]
    told = first_use_asks((), (), [question], folder=folder)
    (asked,) = told["ask_now"]
    assert asked["prompt"]["title"] == f"{folder['en']} {plain['prompt']['title']}"
    assert asked["prompt_zh"]["title"] == f"{folder['zh-CN']} {plain['prompt_zh']['title']}"
    assert asked["relay"] == plain["relay"] and folder["en"] not in told["before_first_use"]
    shown = first_use_asks((), (), [question | {"on_the_page": True}], folder=folder)
    assert shown["before_first_use"][-1] == folder["en"] and shown["ask_now"] == []
