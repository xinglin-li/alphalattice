"""Where each installed form finds the retrieval runtime, and where its setup writes it."""

from __future__ import annotations

import os
import sys
from importlib.machinery import ModuleSpec, PathFinder
from pathlib import Path

import pytest

from alphalattice.interface.local_application import retrieval_environment as setup

TEST_SOURCE = "src/alphalattice/interface/local_application/retrieval_environment.py"


def _installed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """An installed distribution's resource root, with its user cache folder under tmp."""
    runtime = tmp_path / "uv-cache" / "archive-v0" / "abc" / "alphalattice" / "_runtime"
    (runtime / "config" / "release").mkdir(parents=True)
    (runtime / "config" / "requirements-retrieval.lock").write_text(
        'fastembed==0.8.0\nnumpy==2.5.1\nwin32-setctime==1.2.0; sys_platform == "win32"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(setup, "PLAYPEN", runtime)
    monkeypatch.setattr(setup, "ADDITIONS", runtime / "config" / "requirements-retrieval.lock")
    monkeypatch.setattr(
        setup, "RUNTIME_REQUIREMENTS", runtime / "config/release/runtime-requirements.txt"
    )
    monkeypatch.setattr(
        setup, "RUNTIME_OVERRIDES", runtime / "config/release/runtime-overrides.txt"
    )
    monkeypatch.setenv("ALPHALATTICE_CACHE_ROOT", str(tmp_path / "user-cache"))
    return runtime


@pytest.mark.proves("local_application.installed_launcher_with_retrieval_needs_no_setup")
def test_a_launcher_whose_environment_holds_the_additions_needs_no_setup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A uvx launch given the release's runtime requirements reads FastEmbed where it runs."""
    _installed(monkeypatch, tmp_path)
    monkeypatch.setattr(sys, "path", list(sys.path))
    held = [*sys.path]
    monkeypatch.setattr(
        setup.importlib.util,
        "find_spec",
        lambda name: ModuleSpec(name, None) if name == "fastembed" else None,
    )
    assert setup.load() is True
    assert sys.path == held
    assert not (tmp_path / "user-cache").exists()


@pytest.mark.proves("local_application.installed_retrieval_setup_builds_its_own_environment")
def test_a_wheel_without_the_additions_builds_them_outside_the_environment_that_runs_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The setup writes into the user's cache folder, pinned by the release, never sys.prefix."""
    _installed(monkeypatch, tmp_path)
    steps = setup.install_steps(offline=True)
    built = setup.declared_environment()
    assert built.parent == tmp_path / "user-cache" / "retrieval-environments"
    assert setup.trace_path() == built.with_name(built.name + "-setup.log")
    python = built / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    assert steps == [
        ("venv", "--python", sys.executable, "--allow-existing", str(built),
         "--offline"),
        ("pip", "install", "--python", str(python), "fastembed", "numpy",
         'win32-setctime; sys_platform == "win32"',
         "--constraints", "runtime-requirements.txt", "--overrides", "runtime-overrides.txt",
         "--offline"),
    ]  # fmt: skip
    assert not any(str(tmp_path / "uv-cache") in str(target) for target in (built, python))


@pytest.mark.proves("local_application.installed_retrieval_setup_builds_its_own_environment")
def test_an_installed_process_reads_the_environment_its_setup_built(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Host started before the setup reads the built environment's packages with no restart,
    once a process, and its stop takes the path back."""
    _installed(monkeypatch, tmp_path)
    built = setup.declared_environment()
    version = ".".join(str(part) for part in sys.version_info[:2])
    site = built / (
        "Lib/site-packages" if os.name == "nt" else f"lib/python{version}/site-packages"
    )
    (site / "fastembed").mkdir(parents=True)
    (built / "pyvenv.cfg").write_text(f"version_info = {version}.0\n", encoding="utf-8")
    monkeypatch.setattr(sys, "path", list(sys.path))

    def find_spec(name: str) -> ModuleSpec | None:
        """FastEmbed is found only once the built environment's site is on the path."""
        return ModuleSpec(name, None) if name == "fastembed" and str(site) in sys.path else None

    monkeypatch.setattr(setup.importlib.util, "find_spec", find_spec)
    assert setup.load() is True
    assert sys.path[-1] == str(site)
    assert setup.load() is True and list(sys.path).count(str(site)) == 1  # once a process
    setup.release()  # the Host that read it stopped
    assert str(site) not in sys.path


@pytest.mark.proves("local_application.checkout_retrieval_setup_builds_beside_its_lock")
def test_a_checkout_builds_its_retrieval_environment_beside_its_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An editable checkout syncs its own lock beside it and adds the pinned retrieval lock."""
    checkout = tmp_path / "checkout"
    (checkout / "config").mkdir(parents=True)
    (checkout / "pyproject.toml").touch()
    (checkout / "uv.lock").touch()
    environment = checkout / ".venv-retrieval"
    for name, value in {
        "PLAYPEN": checkout,
        "LOCK": checkout / "uv.lock",
        "ENVIRONMENT": environment,
        "ADDITIONS": checkout / "config" / "requirements-retrieval.lock",
    }.items():
        monkeypatch.setattr(setup, name, value)
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    assert setup.declared_environment() == environment
    version = ".".join(str(part) for part in sys.version_info[:2])
    site = environment / (
        "Lib/site-packages" if os.name == "nt" else f"lib/python{version}/site-packages"
    )
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(
        setup.importlib.util,
        "find_spec",
        lambda name: PathFinder.find_spec(name, [str(site)]) if str(site) in sys.path else None,
    )
    original = tuple(sys.path)
    assert not setup.available()
    (site / "fastembed").mkdir(parents=True)
    (site / "fastembed" / "__init__.py").touch()
    (environment / "pyvenv.cfg").write_text(f"version_info = {version}.0\n", encoding="utf-8")
    assert setup.available()
    assert tuple(sys.path) == original
    assert setup.install_steps(offline=False) == [
        ("sync", "--project", str(checkout), "--locked", "--all-extras", "--group", "dev"),
        ("pip", "install", "--python", str(python), "-r", str(setup.ADDITIONS)),
    ]
