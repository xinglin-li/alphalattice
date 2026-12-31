"""What a cut return of a data root is mended to, and who may have the root meanwhile."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from alphalattice.foundation.data_layer import root_return
from alphalattice.foundation.data_layer.backup import first_write
from alphalattice.foundation.data_layer.root_return import RootReturnError
from alphalattice.kernel.files import ReplaceBlocked
from alphalattice.kernel.storage import hold, host_lease_path, return_lock, returns, write_return

pytestmark = pytest.mark.proves("data_layer.a_cut_return_gives_the_root_its_name_again")
TEST_SOURCE = "src/alphalattice/foundation/data_layer/root_return.py"


def folder(path: Path, identity: str) -> Path:
    (path / "machine").mkdir(parents=True)
    (path / "machine/identity").write_text(identity, encoding="ascii")
    return path


def standing(at: Path) -> dict[str, str]:
    """Each folder beside the root, and the root, by whose it is."""
    named = (one for one in at.iterdir() if one.is_dir())
    return {one.name: (one / "machine/identity").read_text("ascii") for one in named}


@pytest.fixture
def cut(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A root whose return was cut between its two renames: it stands beside its place."""
    monkeypatch.setattr(returns, "replace_durably", Path.replace)
    monkeypatch.setattr(root_return, "LOCK_DELAYS", ())
    folder(tmp_path / "data-aside", "the person's")
    folder(tmp_path / ".data.staged", "new")
    record = {"told": {"backup": "kept"}, "at": "then", "asked": "May I?", "said": "yes"}
    root = tmp_path / "data"
    write_return(root, {**record, "aside": "data-aside", "staged": ".data.staged", "identity": "n"})
    return root


def taken_up(root: Path) -> Any:
    return root_return._taken_up(root, lambda: None)


def test_the_root_has_its_name_again_before_anything_else_is_done(cut: Path) -> None:
    record = taken_up(cut)
    assert record["said"] == "yes"  # the return goes on by it
    assert standing(cut.parent) == {"data": "the person's"} and len([*cut.parent.iterdir()]) == 1


def test_a_root_made_meanwhile_is_set_aside_under_a_name_of_its_own(cut: Path) -> None:
    """An earlier release knows no record. Nothing of the root it made is lost, and it does not
    keep the person's own from its place."""
    folder(cut, "another's")
    taken_up(cut)
    found = standing(cut.parent)
    assert found.pop("data") == "the person's"
    ((name, whose),) = found.items()
    assert whose == "another's" and name.startswith("data-set-aside-")


def test_a_root_that_cannot_have_its_name_yet_keeps_its_record(
    cut: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another program reads the folder: the same line, run again, still finds what was cut."""

    def held(_built: Path, target: Path) -> None:
        raise ReplaceBlocked(target)

    with monkeypatch.context() as patch:
        patch.setattr(root_return, "rename_folder", held)
        patch.setattr(root_return, "programs_using", lambda at: (f"a-scanner.exe in {at.name}",))
        with pytest.raises(RootReturnError, match="cut_held") as refused:
            taken_up(cut)
        assert refused.value.in_use_by == ("a-scanner.exe in data-aside",)
    assert returns.returning(cut) == returns.CUT
    taken_up(cut)
    assert standing(cut.parent) == {"data": "the person's"}


def test_a_second_return_is_refused_while_one_runs(cut: Path) -> None:
    with closing(hold(return_lock(cut))) as held:
        assert held
        with pytest.raises(RootReturnError, match="going_on"), root_return._alone(cut):
            pytest.fail("two returns had one root")


def test_a_root_a_host_has_is_not_taken_from_it(cut: Path) -> None:
    root = folder(cut.with_name("another"), "a Host's")
    with closing(hold(host_lease_path(root))) as held:
        assert held
        with pytest.raises(RootReturnError, match="still_running"), root_return._owned(root):
            pytest.fail("the root was taken")


def test_the_answer_says_where_the_note_is_while_its_folder_has_none(cut: Path) -> None:
    record = {"aside": "data-aside", "told": {"backup": "kept"}}
    kept = returns.return_record(cut)
    assert root_return._answer(cut, record)["note_kept_in"] == str(kept)
    kept.unlink()
    answer = root_return._answer(cut, record)
    assert "note_kept_in" not in answer and answer["set_aside"] == str(cut.with_name("data-aside"))


UPGRADE = [("upgrade.progress", "ws", "started"), ("upgrade.progress", "ws", "completed")]
SWEEP = [("task.requested", "t", "study_verification_sweep"), ("task.saved", "t", None)]


@pytest.mark.parametrize(
    ("events", "first"),
    [
        pytest.param([("goal.set", "g", None)], None, id="no upgrade begun since"),
        pytest.param([*UPGRADE, ("cli.call", None, None), *SWEEP], None, id="started and read"),
        pytest.param([UPGRADE[0], ("goal.set", "g", None), UPGRADE[1]], None, id="moved by it"),
        pytest.param([*UPGRADE, *SWEEP, ("goal.set", "g", None)], 5, id="a goal"),
        pytest.param([*UPGRADE, ("task.saved", "resumed", None)], 3, id="a Task that went on"),
        pytest.param([*UPGRADE, ("of.a.later.release", "x", None)], 3, id="a kind not known"),
    ],
)
def test_the_way_back_ends_at_the_later_releases_first_write(
    events: list[tuple[str, str, str | None]], first: int | None
) -> None:
    """A start, a read and what an upgrade moves are none."""
    told = [(name, whose, word, word, nth) for nth, (name, whose, word) in enumerate(events, 1)]
    assert first_write(told) == first


def test_two_folders_set_aside_in_one_second_have_names_of_their_own(tmp_path: Path) -> None:
    assert len({root_return._aside(tmp_path / "data") for _ in range(20)}) == 20
