"""A strategy's file written from another of the same workspace."""

from __future__ import annotations

from pathlib import Path

import pytest

from alphalattice.control.task_control.strategy_authoring import came_from, new_strategy
from alphalattice.control.task_control.strategy_file import STRATEGY

TEST_SOURCE = "src/alphalattice/control/task_control/strategy_authoring.py"


@pytest.mark.proves("task_control.a_new_strategy_keeps_which_of_its_own_it_came_from")
def test_a_file_written_from_one_of_the_workspaces_own_says_which(tmp_path: Path) -> None:
    """An agent varies its own version: each copy is that file as it stood, names itself, and says
    the bytes it came from, once however long the line of copies."""
    first = tmp_path / new_strategy(tmp_path, "first", {}, start="momentum")["file"]
    fewer = first.read_text("utf-8").replace("HOLD = 35", "HOLD = 20")
    first.write_text(fewer, "utf-8-sig", newline="\r\n")  # as an editor on Windows leaves it

    second = tmp_path / new_strategy(tmp_path, "second", {}, start="first")["file"]
    third = tmp_path / new_strategy(tmp_path, "third", {}, start="second")["file"]

    files = [STRATEGY.read(path.read_bytes()) for path in (first, second, third)]
    assert [came_from(file) for file in files] == [None, files[0].hash, files[1].hash]
    line = f'came_from = "{files[0].hash}"  # strategies/first.py as it stood\n'
    own = second.read_text("utf-8")
    assert own.count(line) == 1 and "\r" not in own
    assert own.replace(line, "") == fewer.replace("check first`", "check second`")
    assert third.read_text("utf-8").count("came_from = ") == 1


@pytest.mark.proves("task_control.a_new_strategy_keeps_which_of_its_own_it_came_from")
def test_an_explicit_start_uses_the_workspaces_edited_example(tmp_path: Path) -> None:
    """A workspace edit of a shipped start is what its next version copies and names."""
    first = (
        tmp_path / new_strategy(tmp_path, "strongest-twenty", {}, start="strongest-twenty")["file"]
    )
    first.write_text(first.read_text("utf-8").replace("HOLD = 20", "HOLD = 19"), "utf-8")
    answer = new_strategy(tmp_path, "strongest-next", {}, start="strongest-twenty")
    own = (tmp_path / answer["file"]).read_bytes()

    assert b"HOLD = 19" in own
    assert came_from(STRATEGY.read(own)) == STRATEGY.read(first.read_bytes()).hash
    assert answer["source"] == "strategies/strongest-twenty.py"


@pytest.mark.proves("task_control.a_new_strategy_keeps_which_of_its_own_it_came_from")
@pytest.mark.parametrize("placement", ["before", "after", "after-unicode-line-separator"])
def test_a_new_version_replaces_the_whole_parent_statement(tmp_path: Path, placement: str) -> None:
    """A three-line source statement leaves no fragments or damage to either neighbor."""
    first = tmp_path / new_strategy(tmp_path, "first", {})["file"]
    original = first.read_text("utf-8").splitlines(keepends=True)
    at = next(index for index, line in enumerate(original) if line.startswith("name = "))
    if placement != "before":
        at += 1
    original[at:at] = ["came_from = (\n", '    "earlier"\n', ")\n"]
    if placement == "after-unicode-line-separator":
        original[0] = original[0].replace("\n", "\u2028Second title line.\n")
    source = "".join(original)
    first.write_text(source, "utf-8")
    answer = new_strategy(tmp_path, "next", {}, start="first")
    own = (tmp_path / answer["file"]).read_bytes()

    assert b'"earlier"' not in own
    assert came_from(STRATEGY.read(own)) == STRATEGY.read(first.read_bytes()).hash
    copied = "".join(
        line for line in own.decode().splitlines(keepends=True) if not line.startswith("came_from")
    )
    assert copied == "".join(original[:at] + original[at + 3 :]).replace(
        "check first", "check next"
    )


@pytest.mark.proves("task_control.a_new_strategy_keeps_which_of_its_own_it_came_from")
@pytest.mark.parametrize("start", ["nobody", "../first", "broken", "strongest-twenty"])
def test_a_start_that_is_no_strategy_is_refused(tmp_path: Path, start: str) -> None:
    """One that is not there, is outside the folder or does not read as a strategy: nothing is
    written."""
    (tmp_path / "strategies").mkdir()
    (tmp_path / "strategies" / "broken.py").write_text("def positions(day:\n", "utf-8")
    (tmp_path / "strategies" / "strongest-twenty.py").write_text("def positions(day:\n", "utf-8")
    with pytest.raises(ValueError, match=r"strategy_new\.start_unknown:"):
        new_strategy(tmp_path, "mine", {}, start=start)
    assert not (tmp_path / "strategies" / "mine.py").exists()
