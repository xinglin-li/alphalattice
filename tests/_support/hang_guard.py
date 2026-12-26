"""The bound of a real child process: its test's own hang guard, never a hand-picked wait."""

from __future__ import annotations

import os

import pytest

from devtools.testing.collection import ARMED


def suite_bound(request: pytest.FixtureRequest) -> float:
    """This test's own hang guard, its timeout mark scaled as the harness scales it, less a tenth
    so that a child bounded by it reports before the guard ends the test. A fixture that many tests
    share runs under the guard of the one that asked for it first."""
    marker = request.node.get_closest_marker("timeout")
    if marker is None and ARMED:
        marker = ARMED["item"].get_closest_marker("timeout")
    seconds = float(marker.args[0]) if marker is not None and marker.args else 60.0
    return 0.9 * seconds * float(os.environ.get("ALPHALATTICE_TIMEOUT_FACTOR", "1"))
