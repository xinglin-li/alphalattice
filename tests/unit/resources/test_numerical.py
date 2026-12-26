"""A Mac without an OpenMP runtime of its own trains with the one scikit-learn brings."""

import os
from types import SimpleNamespace

import pytest

from alphalattice.kernel import resources
from alphalattice.kernel.config import Config, current, using
from alphalattice.kernel.resources import numerical

TEST_SOURCE = "src/alphalattice/kernel/resources/numerical.py"


@pytest.fixture
def packages(monkeypatch, tmp_path):
    """A Mac's installed packages: scikit-learn with the libraries its wheel brings."""
    package = tmp_path / "sklearn"
    (package / ".dylibs").mkdir(parents=True)
    (package / ".dylibs" / "libomp.dylib").write_bytes(b"")
    monkeypatch.setattr(numerical, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(
        numerical, "find_spec", lambda _: SimpleNamespace(origin=str(package / "__init__.py"))
    )
    monkeypatch.setattr(numerical, "INSTALLED_OPENMP", (str(tmp_path / "homebrew.dylib"),))
    monkeypatch.setattr(resources, "LATE_OPENMP", [])
    monkeypatch.setenv(resources.OPENMP_SEARCH, "before")
    return package


@pytest.mark.proves("resources.a_mac_needs_no_openmp_of_its_own")
@pytest.mark.parametrize(
    ("inherited", "searched"),
    [
        ({}, os.pathsep.join(("/usr/local/lib", "/usr/lib"))),
        ({resources.OPENMP_SEARCH: "/their/own"}, "/their/own"),
    ],
    ids=("by-default", "the-person-named-folders"),
)
def test_every_process_a_mac_starts_looks_last_in_scikit_learns_folder(
    monkeypatch, packages, inherited, searched
):
    """What the person installed or named is looked in first, and a second start adds nothing."""
    expected = searched + os.pathsep + str(packages / ".dylibs")
    with using(Config(inherited)):
        resources.bound_native_threads(1)
        assert current().child_environment()[resources.OPENMP_SEARCH] == expected
        assert os.environ[resources.OPENMP_SEARCH] == expected
        resources.bound_native_threads(1)
        assert current().child_environment()[resources.OPENMP_SEARCH] == expected
        assert resources.openmp_search_is_late()  # this process started without it
        monkeypatch.setattr(resources, "LATE_OPENMP", [])  # a child it starts
        resources.bound_native_threads(1)
        assert not resources.openmp_search_is_late()


@pytest.mark.proves("resources.a_mac_needs_no_openmp_of_its_own")
@pytest.mark.parametrize("absent", ["not-a-mac", "no-package", "no-runtime", "installed"])
def test_a_process_with_no_runtime_to_bring_starts_its_children_as_before(
    monkeypatch, packages, absent
):
    """Windows and Linux are unchanged, and so is a Mac whose packages bring no runtime, or whose
    person installed one."""
    if absent == "not-a-mac":
        monkeypatch.setattr(numerical, "sys", SimpleNamespace(platform="linux"))
    elif absent == "no-package":
        monkeypatch.setattr(numerical, "find_spec", lambda _: None)
    elif absent == "installed":
        (packages.parent / "homebrew.dylib").write_bytes(b"")
    else:
        (packages / ".dylibs" / "libomp.dylib").unlink()
    with using(Config({})):
        resources.bound_native_threads(1)
        assert resources.OPENMP_SEARCH not in current().child_environment()
    assert os.environ[resources.OPENMP_SEARCH] == "before"
    assert not resources.openmp_search_is_late()
    assert (resources.bundled_openmp() is None) == (absent != "installed")
