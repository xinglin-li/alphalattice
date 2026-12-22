"""The process config port holds and serves its admitted environment snapshot."""

import logging
import os
from pathlib import Path

import pytest

from alphalattice.capabilities.knowledge.model_store import default_store_root
from alphalattice.kernel.config import (
    BACKUP_ROOT_ENV,
    CACHE_ROOT_ENV,
    DATA_ROOT_ENV,
    ROOTS_EXPLICIT_ENV,
    Change,
    Config,
    RootUnpinnedError,
    RootUnresolvableError,
    backup_root,
    cache_root,
    current,
    data_root,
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


_ROOTS = {
    # reader: (its variable, its call, its default under LOCALAPPDATA, under XDG)
    "data": (DATA_ROOT_ENV, data_root, "local/AlphaLattice", "xdg-data/alphalattice"),
    "cache": (CACHE_ROOT_ENV, cache_root, "local/AlphaLatticeCache", "xdg-cache/alphalattice"),
    "backup": (
        BACKUP_ROOT_ENV,
        backup_root,
        "local/AlphaLattice/backups",
        "xdg-data/alphalattice/backups",
    ),
    "model-store": (
        "ALPHALATTICE_MODEL_STORE",
        default_store_root,
        "local/AlphaLattice/models",
        "xdg-data/alphalattice/models",
    ),
}


@pytest.mark.proves("config.a_root_is_its_setting_else_its_default_unless_roots_are_explicit")
@pytest.mark.parametrize("reader", ("data", "cache", "backup", "model-store"))
@pytest.mark.parametrize(
    "form", ("explicit-unset", "explicit-unresolvable", "explicit-set", "default")
)
def test_a_root_is_its_setting_else_its_default_unless_roots_must_be_explicit(
    reader: str, form: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """Each root reader returns its set folder, else its platform default, unless roots must be
    explicit, where an unset or unresolvable root is refused by name and no default is used."""
    name, read, windows, elsewhere = _ROOTS[reader]
    for other, *_ in _ROOTS.values():
        monkeypatch.delenv(other, raising=False)
    monkeypatch.delenv(ROOTS_EXPLICIT_ENV, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg-cache"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))  # the model store reads a home pointer
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    if form != "default":
        monkeypatch.setenv(ROOTS_EXPLICIT_ENV, "1")
    if form == "explicit-set":
        (tmp_path / "set").mkdir()
        monkeypatch.setenv(name, str(tmp_path / "set"))
        assert read() == tmp_path / "set"
    elif form == "explicit-unresolvable":
        monkeypatch.setenv(name, str(tmp_path / "missing"))
        with pytest.raises(RootUnresolvableError, match=r"^config\.root_unresolvable: ") as refused:
            read()
        assert refused.value.fields() == {"variable": name, "value": str(tmp_path / "missing")}
        assert not (tmp_path / "local").exists() and not (tmp_path / "xdg-data").exists()
    elif form == "explicit-unset":
        with pytest.raises(RootUnpinnedError, match=f"^config.root_unpinned: {name} is unset"):
            read()
        assert not (tmp_path / "local").exists() and not (tmp_path / "xdg-data").exists()
    else:
        assert read() == tmp_path / (windows if os.name == "nt" else elsewhere)
