"""What stands beside a data root while it goes back to a backup, and what a start is told by it."""

from __future__ import annotations

import json
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from alphalattice.kernel.files import ReplaceBlocked
from alphalattice.kernel.storage import port, returns
from alphalattice.kernel.storage.returns import CUT, RUNNING, returning, settle_return

pytestmark = pytest.mark.proves("storage.a_start_reads_what_a_return_left")
TEST_SOURCE = "src/alphalattice/kernel/storage/returns.py"
TOLD = {"told": {"backup": "kept"}, "at": "then", "asked": "May I?", "said": "yes"}


def folder(path: Path, identity: str) -> Path:
    (path / "machine").mkdir(parents=True)
    (path / "machine/identity").write_text(identity, encoding="ascii")
    return path


def left(root: Path, **said: Any) -> None:
    """The record as a return that was cut leaves it, the root set aside as `data-aside`."""
    record = {**TOLD, "aside": "data-aside", "staged": ".data.staged", "identity": "new", **said}
    returns.write_return(root, record)


@pytest.fixture(autouse=True)
def at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(returns, "LOOKS", ())
    monkeypatch.setattr(returns, "replace_durably", Path.replace)


@pytest.mark.parametrize(
    ("stands", "aside", "told"),
    [
        ("old", False, None),
        ("new", True, None),
        (None, True, CUT),
        (None, False, CUT),
        ("another's", True, CUT),
    ],
    ids=["before", "after", "between", "gone", "one made meanwhile"],
)
def test_a_start_is_told_of_a_cut_only_where_the_root_is_not_in_its_place(
    tmp_path: Path, stands: str | None, aside: bool, told: str | None
) -> None:
    root = tmp_path / "data"
    if stands is not None:
        folder(root, stands)
    if aside:
        folder(tmp_path / "data-aside", "old")
    assert returning(root) is None
    left(root)
    assert returning(root) == told


def test_a_return_that_runs_is_told_as_such_wherever_the_root_is(tmp_path: Path) -> None:
    """It holds its lock; who has the lock itself sees none beside it."""
    root = folder(tmp_path / "data", "old")
    left(root)
    with closing(port.hold(returns.return_lock(root))) as held:
        assert held and returning(root) == RUNNING and returning(root, alone=True) is None


@pytest.mark.parametrize("damaged", ["{", "[]"])
def test_a_record_another_hand_was_at_hides_no_root_that_stands(
    tmp_path: Path, damaged: str
) -> None:
    root = tmp_path / "data"
    returns.return_record(root).write_text(damaged, encoding="utf-8")
    assert returning(root) == CUT
    folder(root, "old")
    assert returning(root) is None


def test_what_a_return_left_goes_and_the_folder_set_aside_has_its_note(tmp_path: Path) -> None:
    root, aside = folder(tmp_path / "data", "new"), folder(tmp_path / "data-aside", "old")
    folder(tmp_path / ".data.staged", "half")
    left(root)
    returns.return_lock(root).touch()
    settle_return(root)
    assert sorted(one.name for one in tmp_path.iterdir()) == ["data", "data-aside"]
    said = json.loads((aside / returns.SET_ASIDE).read_text("utf-8"))
    assert said == {"backup": "kept", "at": "then", "asked": "May I?", "said": "yes"}


def test_the_record_stays_while_its_note_cannot_be_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It alone holds the person's words, and the next start writes them."""
    root, aside = folder(tmp_path / "data", "new"), folder(tmp_path / "data-aside", "old")
    left(root)

    def full(*_: object) -> None:
        raise OSError("No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(returns, "replace_durably", full)
        settle_return(root)
    assert returns.return_record(root).is_file() and not (aside / returns.SET_ASIDE).exists()
    settle_return(root)
    assert not returns.return_record(root).exists() and (aside / returns.SET_ASIDE).is_file()


def test_a_lock_another_process_keeps_is_said_after_the_last_ask(tmp_path: Path) -> None:
    lock = tmp_path / "lock"
    asked: list[int] = []
    with closing(port.hold(lock)) as held:
        assert held
        with pytest.raises(ReplaceBlocked):
            port.hold_soon(lock, (0.0, 0.0), meanwhile=lambda: asked.append(1))
    assert len(asked) == 3
    port.hold_soon(lock, ()).close()
