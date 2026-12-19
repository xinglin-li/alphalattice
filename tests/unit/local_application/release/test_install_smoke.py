"""The install smoke launches the wheel it built with the documented command's flags."""

import itertools
import zipfile
from pathlib import Path

import pytest
from scripts.release import install_smoke

TEST_SOURCE = "scripts/release/install_smoke.py"


@pytest.mark.proves("local_application.release_install_checks_exact_package_versions")
@pytest.mark.parametrize(
    ("case", "refusal"),
    [
        pytest.param("locked", None, id="locked"),
        pytest.param("wrong-version", "installed_graph_mismatch", id="wrong-version"),
        pytest.param("missing-extra", "installed_graph_mismatch", id="missing-extra"),
        pytest.param("unexpected-package", "installed_graph_mismatch", id="unexpected-package"),
        pytest.param(
            "dropped-package-present", "installed_graph_mismatch", id="dropped-package-present"
        ),
        pytest.param("obsolete-override", "override_unneeded", id="obsolete-override"),
    ],
)
def test_release_install_requires_the_exact_locked_versions(case: str, refusal: str | None) -> None:
    """requirement: exact installed versions are required and an obsolete override is refused."""
    pins = {"alphalattice": "0.2.16", "hub": "1.0", "extra": "2.0", "hf-xet": "1.6"}
    installed = {"alphalattice": "0.2.16", "hub": "1.0", "extra": "2.0"}
    if case == "wrong-version":
        installed["hub"] = "1.1"
    elif case == "missing-extra":
        installed.pop("extra")
    elif case == "unexpected-package":
        installed["unknown"] = "1"
    elif case == "dropped-package-present":
        installed["hf-xet"] = "1.6"
    inventory = [
        dict(
            name=name,
            version=version,
            requires=["hf-xet"] if name == "hub" and case != "obsolete-override" else [],
        )
        for name, version in installed.items()
    ]
    if refusal is not None:
        with pytest.raises(ValueError, match=rf"install_smoke\.{refusal}"):
            install_smoke.checked_graph(pins, {"hf-xet"}, inventory, {}, {})
    else:
        assert install_smoke.checked_graph(pins, {"hf-xet"}, inventory, {}, {}) == installed


@pytest.mark.proves("local_application.release_install_checks_exact_package_versions")
@pytest.mark.parametrize(
    ("line", "expected"),
    [
        pytest.param("Hub==1.0", {"hub": "1.0"}, id="exact"),
        pytest.param("hub==1.0; sys_platform == 'darwin'", {}, id="inactive-exact"),
        pytest.param("hub", None, id="bare"),
        pytest.param("hub @ https://example.invalid/hub.whl", None, id="direct-reference"),
        pytest.param("hub>=1,<2", None, id="range"),
        pytest.param("hub==1.*", None, id="wildcard"),
        pytest.param("hub===custom", None, id="non-version"),
        pytest.param("hub=>1", None, id="malformed"),
        pytest.param("hub; sys_platform == 'darwin'", None, id="inactive-invalid"),
    ],
)
def test_release_lock_refuses_inexact_pins_by_name(line: str, expected: dict | None) -> None:
    """requirement: each lock record declares one exact version, or names the invalid line."""
    environment = {"sys_platform": "win32"}
    if expected is not None:
        assert install_smoke.locked_versions(line, environment) == expected
    else:
        with pytest.raises(ValueError, match=r"^install_smoke\.lock_pin_invalid:") as error:
            install_smoke.locked_versions(line, environment)
        assert str(error.value) == f"install_smoke.lock_pin_invalid: {line}"


@pytest.mark.proves("local_application.the_install_smoke_launches_its_build_on_its_python")
@pytest.mark.parametrize(
    ("requires", "python", "refusal", "guide_shell"),
    [
        pytest.param(">=3.14,<3.15", "3.14", None, None, id="this-tree"),
        pytest.param(">=3.12,<3.13", "3.12", None, None, id="an-earlier-release"),
        pytest.param(">=3.14,<3.15", "3.12", "launcher_python_mismatch", None, id="stale-launcher"),
        pytest.param(">=3.14,<3.15", None, "launcher_python_missing", None, id="missing-python"),
        # One shell's line in the install guide behind the other: refused by name before the
        # two shells' launchers are compared.
        pytest.param(
            ">=3.14,<3.15", "3.12", "launcher_python_mismatch", "bash", id="stale-bash-line"
        ),
        pytest.param(
            ">=3.14,<3.15", None, "launcher_python_missing", "powershell", id="missing-ps-line"
        ),
    ],
)
def test_the_smoke_launches_its_wheel_on_the_python_that_wheel_declares(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    requires: str,
    python: str | None,
    refusal: str | None,
    guide_shell: str | None,
) -> None:
    """Only the built wheel and its sidecars replace the documented launch arguments."""
    wheel = tmp_path / "alphalattice-0.0.0-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as package:
        package.writestr(
            "alphalattice-0.0.0.dist-info/METADATA",
            "Metadata-Version: 2.4\nName: alphalattice\nVersion: 0.0.0\n"
            f"Requires-Python: {requires}\n",
        )
    command = [
        "uvx",
        "--isolated",
        *(("--python", python) if python is not None else ()),
        *("--from", "published.whl"),
        *("--with-requirements", "published-req.txt", "--overrides", "published-over.txt"),
        *("alphalattice", "--workspace", "./alphalattice-workspace", "serve", "--no-browser"),
    ]
    if guide_shell is not None:
        current = [*command[:2], "--python", "3.14", *command[2 + 2 * (python is not None) :]]
        lines = {
            shell: " ".join(command if shell == guide_shell else current)
            for shell in ("powershell", "bash")
        }
        root = tmp_path / "tree"
        guide = root / "docs/public-source/install.md"
        guide.parent.mkdir(parents=True)
        guide.write_text(
            "".join(f"```{shell}\n{line}\n```\n\n" for shell, line in lines.items()),
            encoding="utf-8",
        )
        for name in ("README.md", "README.zh-CN.md"):
            (root / name).write_text(f"```powershell\n{lines['powershell']}\n```\n", "utf-8")
        monkeypatch.setattr(install_smoke, "ROOT", root)
        with pytest.raises(SystemExit, match=rf"install_smoke\.{refusal}"):
            install_smoke.documented_launcher(wheel=wheel)
        return
    if refusal is not None:
        with pytest.raises(SystemExit, match=rf"install_smoke\.{refusal}"):
            install_smoke.wheel_launcher(command, wheel, "built.whl", "req.txt", "over.txt")
        return
    argv = install_smoke.wheel_launcher(command, wheel, "built.whl", "req.txt", "over.txt")
    assert argv[-5:] == command[-5:]
    flags = dict(itertools.pairwise(argv))
    assert flags["--python"] == python
    assert (flags["--from"], flags["--with-requirements"], flags["--overrides"]) == (
        "built.whl",
        "req.txt",
        "over.txt",
    )


@pytest.mark.proves("local_application.the_install_smoke_launches_its_build_on_its_python")
def test_a_release_folder_twin_is_not_read_as_the_published_launcher(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The guide's downloaded-folder form, its files named `./`, is no second launcher."""
    launch = "alphalattice --workspace ./alphalattice-workspace serve --no-browser"
    files = ("--from", "{}a.whl", "--with-requirements", "{}r.txt", "--overrides", "{}o.txt")
    published, folder = (
        " ".join(["uvx --isolated --python 3.14", *files, launch]).format(where, where, where)
        for where in ("https://x/", "./")
    )
    guide = tmp_path / "docs/public-source/install.md"
    guide.parent.mkdir(parents=True)
    guide.write_text(
        "".join(
            f"```{shell}\n{line}\n```\n\n"
            for line in (published, folder)
            for shell in ("powershell", "bash")
        ),
        encoding="utf-8",
    )
    for name in ("README.md", "README.zh-CN.md"):
        (tmp_path / name).write_text(f"```powershell\n{published}\n```\n", "utf-8")
    monkeypatch.setattr(install_smoke, "ROOT", tmp_path)
    argv, _ = install_smoke.documented_launcher()
    assert argv[argv.index("--from") + 1] == "https://x/a.whl"
