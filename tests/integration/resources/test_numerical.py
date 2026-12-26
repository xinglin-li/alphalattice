"""LightGBM trains on a Mac that has no OpenMP runtime installed."""

import sys

import pytest
from scripts.release.install_smoke import WITHOUT_OPENMP

from alphalattice.capabilities.domain_contracts import spawn

TEST_SOURCE = "src/alphalattice/kernel/resources/numerical.py"
STARTS = """
import subprocess, sys
from alphalattice.kernel.config import current
from alphalattice.kernel.resources import bound_native_threads
fit = "import lightgbm, numpy as np; x = np.arange(200.0).reshape(-1, 1); " \\
    "print(lightgbm.LGBMRegressor(n_estimators=2, verbosity=-1).fit(x, x[:, 0]).n_iter_)"
if sys.argv[1] == "bounded":
    bound_native_threads(1)
child = subprocess.run([sys.executable, "-c", fit], env=current().child_environment(),
    capture_output=True, text=True, timeout=60)
print(child.stdout.strip() or child.stderr)
"""


@pytest.mark.skipif(sys.platform != "darwin", reason="only macOS packages leave the runtime out")
@pytest.mark.proves("resources.a_mac_trains_with_the_bundled_openmp")
def test_lightgbm_trains_on_a_mac_with_no_openmp_runtime():
    """The same fit fails to load where the starting process named no folder."""

    def fit(start):
        command = [
            "/usr/bin/sandbox-exec",
            "-p",
            WITHOUT_OPENMP,
            sys.executable,
            "-c",
            STARTS,
            start,
        ]
        return spawn.run(command, capture_output=True, text=True, timeout=120).stdout.strip()

    assert "libomp.dylib" in fit("as-before")
    assert fit("bounded") == "2"
