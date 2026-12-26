"""The doctor names a library only where no locked package brings it."""

import sys

import pytest

from alphalattice.interface.local_application import native_setup as setup

TEST_SOURCE = "src/alphalattice/interface/local_application/native_setup.py"


@pytest.mark.proves("local_application.doctor_asks_only_for_what_no_package_brings")
@pytest.mark.parametrize("bundled", [True, False], ids=["a-package-brings-it", "nothing-brings-it"])
def test_a_mac_is_asked_for_openmp_only_where_no_package_brings_it(monkeypatch, tmp_path, bundled):
    """The person is asked once for `brew install libomp`, never when it changes nothing."""
    runtime = tmp_path / "libomp.dylib"
    mac = setup.SYSTEM_LIBRARIES["darwin"]
    openmp = {**mac["libraries"][0], "paths": (), "bundled": lambda: runtime if bundled else None}
    monkeypatch.setattr(setup, "SYSTEM_LIBRARIES", {sys.platform: {**mac, "libraries": (openmp,)}})
    monkeypatch.setattr(setup, "find_library", lambda _: None)
    found = setup._system_library()
    assert found["present"] is bundled
    assert found["found"] == ({"libomp": str(runtime)} if bundled else {})
    assert [library["package"] for library in found["missing"]] == ([] if bundled else ["libomp"])
    if not bundled:
        assert found["install"] == "brew install libomp"
