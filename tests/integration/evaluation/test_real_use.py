"""A real use's folder is put back to the bytes it had."""

import os
from pathlib import Path

import pytest

from devtools.evaluation import real_use

TEST_SOURCE = "src/devtools/evaluation/real_use.py"


def _link(target: Path, place: Path) -> None:
    if os.name == "nt":
        __import__("_winapi").CreateJunction(str(target), str(place))
    else:
        place.symlink_to(target, target_is_directory=True)


@pytest.mark.proves("evaluation.a_folder_is_put_back_and_nothing_beyond_it_moves")
def test_what_a_link_points_at_stays_as_its_folder_is_put_back(tmp_path):
    place, copy, beyond = (tmp_path / name for name in ("place", "copy", "beyond"))
    for folder in (place, beyond):
        folder.mkdir()
        (folder / "kept.txt").write_text("its own", encoding="utf-8")
    _link(beyond, place / "models")
    real_use.make_same(place, copy)
    assert real_use.unlike(place, copy, bytes.hex) == []
    (place / "models").unlink()
    (place / "kept.txt").write_text("changed", encoding="utf-8")
    (place / "grown").mkdir()
    _link(beyond, place / "grown" / "more")  # a sweep that enters it empties what lies beyond

    real_use.make_same(copy, place)

    assert real_use.unlike(place, copy, bytes.hex) == []
    assert os.path.samefile(place / "models", beyond)
    assert (beyond / "kept.txt").read_text(encoding="utf-8") == "its own"
