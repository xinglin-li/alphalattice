"""The install smoke launches the wheel it built with the documented command's flags."""

import itertools
import zipfile
from pathlib import Path

import pytest
from scripts.release import install_smoke

TEST_SOURCE = "scripts/release/install_smoke.py"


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
            f"Metadata-Version: 2.4\nName: alphalattice\nRequires-Python: {requires}\n",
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
