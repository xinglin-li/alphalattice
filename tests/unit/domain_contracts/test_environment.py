"""How an installed data extension's binary is named for the engine's loader."""

import importlib.metadata
import os
from pathlib import Path

import pytest

from alphalattice.capabilities.domain_contracts import environment

TEST_SOURCE = "src/alphalattice/capabilities/domain_contracts/environment.py"


@pytest.mark.proves("domain_contracts.an_extension_loads_from_a_deep_windows_path")
@pytest.mark.parametrize(
    ("path", "windows", "loaded"),
    [
        # The binaries `ducklake_extensions` names from an installation past 260 characters.
        pytest.param(None, os.name == "nt", None, id="installed-deep"),
        pytest.param(
            r"D:\deep folder\x.duckdb_extension",
            True,
            r"\\?\D:\deep folder\x.duckdb_extension",
            id="local",
        ),
        pytest.param(
            r"\\host\share\x.duckdb_extension",
            True,
            r"\\?\UNC\host\share\x.duckdb_extension",
            id="unc",
        ),
        pytest.param(
            r"\\?\D:\x.duckdb_extension", True, r"\\?\D:\x.duckdb_extension", id="prefixed"
        ),
        pytest.param(
            "/opt/env/x.duckdb_extension", False, "/opt/env/x.duckdb_extension", id="posix"
        ),
    ],
)
def test_a_windows_binary_is_named_past_the_path_limit(
    path, windows, loaded, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Windows reads the extended-length form, which lifts the 260-character limit, local or
    UNC; other systems read the path with forward slashes."""
    if path is not None:
        assert environment.loadable(path, windows=windows) == loaded
        return
    deep = tmp_path.joinpath(*("d" * 60 for _ in range(4)))
    monkeypatch.setattr(environment.resources, "files", lambda package: deep / package)
    version = importlib.metadata.version("duckdb")  # the engine the binaries match
    binaries = {
        name: deep / f"duckdb_extension_{name}/extensions/v{version}/{name}.duckdb_extension"
        for name in ("sqlite_scanner", "ducklake")
    }
    expected = {
        name: "\\\\?\\" + str(binary) if windows else binary.as_posix()
        for name, binary in binaries.items()
    }
    assert dict(environment.ducklake_extensions()) == expected
    assert not windows or all(len(named) > 260 for named in expected.values())
