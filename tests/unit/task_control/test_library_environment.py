"""Which environment goes when a data source is forgotten."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from alphalattice.control.task_control import library_environment
from alphalattice.protocols.plugin_contract.data_source import Library

TEST_SOURCE = "src/alphalattice/control/task_control/library_environment.py"
SHARED = Library(packages=("reads-prices==1.0",), sends_by="python")
OWN = Library(packages=("reads-prices==2.0",), sends_by="python")


@pytest.fixture(autouse=True)
def _installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Two installed environments, and the folders of the sources `one` and `two`."""
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(tmp_path / "data"))
    for name, library in (("shared", SHARED), ("own", OWN)):
        folder = tmp_path / "data" / library_environment.FOLDER / name
        folder.mkdir(parents=True)
        told = {"python": library.python, "packages": [*library.packages]}
        told = {"library": told, "installed_at": "2026-08-01"}
        (folder / "library.json").write_text(json.dumps(told), encoding="utf-8")
    for name in ("one", "two"):
        (tmp_path / "plugins" / name).mkdir(parents=True)


def _standing() -> list[str]:
    return [one.folder.name for one in library_environment.environments()]


@pytest.mark.proves("task_control.an_environment_goes_with_its_last_source")
def test_a_shared_environment_goes_with_the_last_source_that_uses_it(tmp_path: Path) -> None:
    """The first that is forgotten leaves it, the second takes it, and what no plan named stays."""
    for name in ("one", "two"):
        library_environment.use(SHARED, tmp_path, name)
    library_environment.use(OWN, tmp_path, "two")
    assert library_environment.used_alone(tmp_path, "one") == []
    assert library_environment.leave(tmp_path, "one", ["shared"])
    assert _standing() == ["own", "shared"]
    alone = [one.folder.name for one in library_environment.used_alone(tmp_path, "two")]
    assert alone == ["own", "shared"]
    assert library_environment.leave(tmp_path, "two", ["shared"])
    assert _standing() == ["own"]


@pytest.mark.proves("task_control.an_environment_goes_with_its_last_source")
def test_a_source_whose_folder_is_gone_holds_no_environment(tmp_path: Path) -> None:
    """A folder removed by hand never keeps a library, one that never ran uses none, and another
    workspace's source of the same name is another source."""
    library_environment.use(SHARED, tmp_path, "removed")
    library_environment.use(SHARED, tmp_path, "one")
    [found] = library_environment.used_alone(tmp_path, "one")
    assert found.folder.name == "shared"
    assert library_environment.used_alone(tmp_path, "two") == []
    other = tmp_path / "other"
    (other / "plugins" / "one").mkdir(parents=True)
    library_environment.use(SHARED, other, "one")
    assert library_environment.used_alone(tmp_path, "one") == []


@pytest.mark.proves("task_control.an_environment_goes_with_its_last_source")
def test_an_environment_in_use_stays_whole_until_it_can_go(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows refuses to move a folder a program runs from: it says so and is asked again."""

    def refuses(*_: object) -> None:
        raise PermissionError("in use")

    library_environment.use(SHARED, tmp_path, "one")
    with monkeypatch.context() as running:
        running.setattr(Path, "rename", refuses)
        assert not library_environment.leave(tmp_path, "one", ["shared"])
    assert _standing() == ["own", "shared"]
    assert library_environment.leave(tmp_path, "one", ["shared"])
    assert _standing() == ["own"]
