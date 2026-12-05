"""Shared numeric and atomic receipt operations for evaluation."""

import json
import math
from pathlib import Path

from alphalattice.kernel.files import DURABLE_REPLACE_DELAYS, replace_with_retry


def number(value: object) -> bool:
    """Only finite nonnegative recorded numbers are additive measurements."""
    try:
        return type(value) in (int, float) and math.isfinite(value) and value >= 0
    except OverflowError:
        return False


def write(path: Path, value: object) -> None:
    temporary = path.with_suffix(".pending")
    temporary.write_text(
        json.dumps(value, indent=2, default=str) + "\n", encoding="utf-8", newline="\n"
    )
    # Shared readers and scanners briefly deny a Windows atomic replacement.
    replace_with_retry(temporary, path, delays=DURABLE_REPLACE_DELAYS)
