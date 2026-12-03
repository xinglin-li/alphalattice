import sys

import pytest

from alphalattice.kernel.telemetry import MemoryPeak, lifetime_peak_bytes, private_bytes

TEST_SOURCE = "src/alphalattice/kernel/telemetry/meter.py"

_NEVER_A_PID = 2**31 - 1
"""No live process holds it: a Windows id is a multiple of four, and POSIX ids stay far below."""


@pytest.mark.proves("telemetry.memory_is_read_as_one_private_quantity")
def test_the_meter_reads_private_bytes_on_every_platform() -> None:
    """This process reads a positive count, a process gone reads None, the lifetime peak covers
    the last reading where its platform keeps one, and a block's peak sees what it wrote."""
    held = private_bytes()
    assert held is not None and held > 0
    assert private_bytes(_NEVER_A_PID) is None
    lifetime = lifetime_peak_bytes()
    if sys.platform.startswith("linux"):
        assert lifetime is None  # Linux keeps no private peak
    else:
        assert lifetime is not None and lifetime >= held
    with MemoryPeak(interval=0.01) as peak:
        ballast = b"\x01" * (64 << 20)  # written, so every platform charges its pages
        assert len(ballast) == 64 << 20
    assert peak.bytes >= held + (32 << 20)
