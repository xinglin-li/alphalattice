"""The install smoke launches the wheel it built with the documented command's flags."""

import hashlib
import itertools
import json
import os
import random
import tomllib
import zipfile
from pathlib import Path

import pytest
from scripts.release import install_smoke, wheel_build

TEST_SOURCE = "scripts/release/install_smoke.py"


@pytest.mark.proves("local_application.release_dependency_loaders_stay_current")
def test_a_release_refuses_an_excused_library_without_its_named_loader(tmp_path: Path) -> None:
    """A reason and a matching load keep a dynamic dependency admissible."""
    (tmp_path / "pyproject.toml").write_text(
        """
[project]
dependencies = ["encoder"]
[project.optional-dependencies]
[tool.deptry.per_rule_ignores]
DEP002 = ["encoder"]
[tool.alphalattice.dependency-uses.encoder]
use = "Local inference"
loader = "src/encoder.py"
module = "encoder"
""",
        encoding="utf-8",
    )
    catalog = tmp_path / "src" / wheel_build.SCRIPT_LIBRARIES
    catalog.parent.mkdir(parents=True)
    catalog.write_text("{}", encoding="utf-8")
    loader = tmp_path / "src/encoder.py"
    loader.write_text(
        'from importlib import import_module\nimport_module("encoder")\n', encoding="utf-8"
    )
    shipped = {"src/encoder.py"}
    wheel_build.check_dependency_uses(tmp_path, shipped)
    with pytest.raises(
        ValueError, match=r"wheel\.dependency_loader_unshipped: encoder: src/encoder.py"
    ):
        wheel_build.check_dependency_uses(tmp_path, set())
    compound_guard = (
        "from typing import TYPE_CHECKING\n"
        "from importlib import import_module\n"
        'if TYPE_CHECKING and enabled:\n    import_module("encoder")\n'
        'import_module("encoder") if enabled and TYPE_CHECKING else None\n'
    )
    for source in (
        '# import_module("encoder")\n',
        "from typing import TYPE_CHECKING\n"
        "from importlib import import_module\n"
        'if TYPE_CHECKING:\n    import_module("encoder")\n',
        compound_guard,
    ):
        loader.write_text(source, encoding="utf-8")
        with pytest.raises(
            ValueError, match=r"wheel.dependency_loader_stale: encoder: src/encoder.py"
        ):
            wheel_build.check_dependency_uses(tmp_path, shipped)
    loader.write_text(compound_guard + 'import_module("encoder")\n', encoding="utf-8")
    wheel_build.check_dependency_uses(tmp_path, shipped)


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


@pytest.mark.proves("local_application.install_smoke_preserves_doctor_report")
@pytest.mark.parametrize(
    "complete", (True, False), ids=("complete", "missing-research-nonblocking")
)
def test_the_install_smoke_keeps_the_whole_doctor_report(tmp_path: Path, complete: bool) -> None:
    """The smoke preserves the refusal details when the doctor omits a required field."""
    report = {
        "failure_code": "native_bridge.project_declaration_missing",
        "detail": "A fixture diagnostic from the doctor",
        "host_readiness": [
            {"key": "python", "facts": {"interpreter": str(tmp_path / "active" / "python")}},
            {
                "key": "installed_leg",
                "facts": {"path_owner": "ACTIVE_ENVIRONMENT", "version": "0.2.15"},
            },
        ],
    }
    if complete:
        report["research_nonblocking"] = True
    stdout = json.dumps(report)
    if not complete:
        with pytest.raises(ValueError, match=r"install_smoke\.doctor_report_invalid") as error:
            install_smoke.read_doctor(stdout, 2, tmp_path / "tools")
        assert stdout in str(error.value)
        return

    assert install_smoke.read_doctor(stdout, 2, tmp_path / "tools") == {
        "exit": 2,
        "attachment": report["failure_code"],
        "installed_leg": "ACTIVE_ENVIRONMENT",
        "version": "0.2.15",
    }


@pytest.mark.proves("local_application.install_smoke_root_is_its_own_real_path")
def test_the_smoke_owns_one_root_that_is_its_own_real_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The smoke's root is its own real path, so a data root under it has one spelling."""
    (tmp_path / "real").mkdir()
    (tmp_path / "other").mkdir()
    monkeypatch.setattr(install_smoke.tempfile, "tempdir", str(tmp_path / "other" / ".." / "real"))
    with install_smoke.owned_root() as root:
        assert os.path.realpath(root) == root and Path(root).parent == (tmp_path / "real").resolve()
    assert not Path(root).exists()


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
        guide = root / "scripts/release/launchers.md"
        guide.parent.mkdir(parents=True)
        guide.write_text(
            "".join(f"```{shell}\n{line}\n```\n\n" for shell, line in lines.items()),
            encoding="utf-8",
        )
        for name in ("README.md", "README.zh-CN.md"):
            (root / name).write_text("irm https://alphalattice.dev/install.ps1 | iex\n", "utf-8")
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
    guide = tmp_path / "scripts/release/launchers.md"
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
        (tmp_path / name).write_text("irm https://alphalattice.dev/install.ps1 | iex\n", "utf-8")
    monkeypatch.setattr(install_smoke, "ROOT", tmp_path)
    argv, _ = install_smoke.documented_launcher()
    assert argv[argv.index("--from") + 1] == "https://x/a.whl"


@pytest.mark.proves("pipeline.the_cut_pins_the_checkout_to_its_release")
def test_the_cut_pins_the_checkout_to_its_wheels_published_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cut writes the plugin, its marketplace entry and Codex's server from the cut wheel:
    its version from PyPI, its tag's runtime files by the sha256 of the wheel's own copies,
    keeping Codex's timeout."""
    monkeypatch.setattr(install_smoke, "release_tools", lambda: b"[]")
    installed = {"command": "alphalattice-mcp", "args": []}
    market = {"plugins": [{"name": "alphalattice", "version": "0"}]}
    files = {
        ".claude-plugin/plugin.json": json.dumps(
            {"version": "0", "mcpServers": {"alphalattice": installed}}
        ),
        ".claude-plugin/marketplace.json": json.dumps(market),
        ".codex/config.toml": (
            'grace_ms = 7\n\n[agents.a]\nconfig_file = "agents/a.toml"\n\n'
            "[mcp_servers.alphalattice]\n"
            'command = "alphalattice-mcp"\n'
            'enabled_tools = ["wait_task", "serve_workspace", "bundle_submit"]\n'
            'tool_timeout_sec = 540\nenv_vars = ["CODEX_HOME"]\n\n[after]\nkept = 1\n'
        ),
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    wheel = tmp_path / "alphalattice-9.8.7-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as package:
        metadata = "Metadata-Version: 2.4\r\nName: alphalattice\r\nVersion: 9.8.7\r\n"
        package.writestr(
            "alphalattice-9.8.7.dist-info/METADATA", metadata + "Requires-Python: >=3.14,<4\r\n"
        )
        package.writestr(
            "alphalattice-9.8.7.dist-info/WHEEL", "Wheel-Version: 1.0\nTag: py3-none-any\n"
        )
        for name in install_smoke.SIDECARS:
            package.writestr(install_smoke.RUNTIME + name, f"{name} bytes")

    install_smoke.pin_checkout(tmp_path, wheel)

    plugin = json.loads((tmp_path / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
    market = json.loads((tmp_path / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
    codex = tomllib.loads((tmp_path / ".codex/config.toml").read_text(encoding="utf-8"))
    server = codex["mcp_servers"]["alphalattice"]
    args = server["args"]
    boot = args.index("-c") + 1
    assert plugin["version"] == market["plugins"][0]["version"] == "9.8.7"
    assert plugin["mcpServers"]["alphalattice"] == {
        "command": "uv",
        "args": args,
        "startup_timeout_sec": server["startup_timeout_sec"],
        "tool_timeout_sec": server["tool_timeout_sec"],
        "env_vars": server["env_vars"],
    }
    assert args[boot + 1] == "alphalattice==9.8.7" and "--python" in args[:boot]
    assert args[args.index("--python") + 1] == "3.14"
    assert args[boot + 2 :: 2] == [
        f"https://github.com/xinglin-li/alphalattice/releases/download/v9.8.7/alphalattice-{name}"
        for name in install_smoke.SIDECARS
    ]
    assert args[boot + 3 :: 2] == [
        hashlib.sha256(f"{name} bytes".encode()).hexdigest() for name in install_smoke.SIDECARS
    ]
    # An older declaration enabled three tools by name; the cut leaves every app the one list.
    assert server.keys() == {
        "command",
        "args",
        "startup_timeout_sec",
        "tool_timeout_sec",
        "env_vars",
    }
    assert server["tool_timeout_sec"] == 540
    assert (codex["grace_ms"], codex["after"]) == (7, {"kept": 1})
    assert codex["agents"]["a"]["config_file"] == "agents/a.toml"
    assert server["startup_timeout_sec"] == install_smoke.NATIVE_STARTUP_SECONDS <= 600
    # A tool list Windows could not start is refused at the cut, never on a person's machine.
    monkeypatch.setattr(install_smoke, "release_tools", lambda: random.Random(0).randbytes(12_000))
    with pytest.raises(ValueError, match=r"^install_smoke\.start_command_too_long: "):
        install_smoke.published_boot("9.8.7", [b"one", b"two"], "3.14")
