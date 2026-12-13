"""The process config port holds and serves its admitted environment snapshot."""

import logging
import os
from pathlib import Path

import pytest

from alphalattice.kernel.config import (
    CACHE_ROOT_ENV,
    Change,
    Config,
    cache_root,
    current,
    declare,
    native_override,
    override,
    using,
)

TEST_SOURCE = "src/alphalattice/kernel/config/port.py"


@pytest.mark.proves("config.environment_access_uses_the_config_port")
@pytest.mark.parametrize(
    "specimen",
    ("port-read", "secret-log", "test-override", "declared-change", "native-override"),
)
def test_the_environment_is_held_and_read_through_its_config_port(
    specimen: str, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The port keeps one snapshot and changes it only through a declaration; a native override
    held for one library's load writes back exactly the native values it found."""
    credential = "planted-secret-for-config-specimen"
    supplied = {
        "OMP_NUM_THREADS": "4",
        "ALPHALATTICE_RETENTION_DAYS": "7",
        "DATABASE_URL": credential,
    }
    reads = 0

    def read():
        nonlocal reads
        reads += 1
        return supplied

    config = Config.capture(read)
    supplied["OMP_NUM_THREADS"] = "11"
    with using(config):
        match specimen:
            case "port-read":
                assert current().get("OMP_NUM_THREADS") == "4"
                policies = current().settings
                assert (policies.cpu_cores, policies.retention_days) == (4, 7)
                assert (
                    policies.process_memory_mode == "enforce"
                )  # unset: each declared tree is held
            case "secret-log":
                logging.getLogger(__name__).warning(
                    "database=%s child=%s",
                    current().secret("DATABASE_URL"),
                    current().child_environment(),
                )
                assert caplog.messages == ["database=<redacted> child=<private child environment>"]
                assert credential not in caplog.text and "DATABASE_URL" not in current().public
            case "test-override":
                with override(Change("test-override", {"OMP_NUM_THREADS": "2"})):
                    assert current().settings.cpu_cores == 2
                assert current().settings.cpu_cores == 4
            case "declared-change":
                changed = declare(Change("operator-policy", {"ALPHALATTICE_NETWORK_DISABLED": "1"}))
                assert current().settings.network_disabled and not config.settings.network_disabled
                assert changed.event.kind == "operator-policy"
                assert changed.event.names == ("ALPHALATTICE_NETWORK_DISABLED",)
            case "native-override":
                monkeypatch.setenv("OPENBLAS_NUM_THREADS", "8")
                monkeypatch.delenv("BLIS_NUM_THREADS", raising=False)
                held = {"OPENBLAS_NUM_THREADS": "1", "BLIS_NUM_THREADS": "1"}
                with native_override(Change("library-load", held)):
                    assert {name: os.environ.get(name) for name in held} == held
                assert os.environ.get("OPENBLAS_NUM_THREADS") == "8"
                assert "BLIS_NUM_THREADS" not in os.environ
                assert current().get("OMP_NUM_THREADS") == "4"  # the snapshot is untouched
    assert reads == 1


@pytest.mark.proves("config.cache_root_is_set_or_the_platform_cache_folder")
def test_the_cache_root_is_its_setting_else_the_platforms_cache_folder(monkeypatch, tmp_path):
    """A set ALPHALATTICE_CACHE_ROOT wins; unset, the root is the platform's cache folder, beside
    and outside the default data root (Windows: LOCALAPPDATA/AlphaLatticeCache; elsewhere
    XDG_CACHE_HOME/alphalattice)."""
    monkeypatch.setenv(CACHE_ROOT_ENV, str(tmp_path / "set"))
    assert cache_root() == tmp_path / "set"
    monkeypatch.delenv(CACHE_ROOT_ENV)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    expected = tmp_path / ("local/AlphaLatticeCache" if os.name == "nt" else "xdg/alphalattice")
    assert cache_root() == Path(expected)
